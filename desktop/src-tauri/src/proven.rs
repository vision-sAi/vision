//! Where a request that carries a computer's key may really go.
//!
//! HTTPS says who answers, and so does this very computer: such an address is used as it is. Plain http (another
//! computer's address on the home network) says nothing: the same address is another machine on another network, and
//! anything between reads what crosses. So before the key goes anywhere, whatever answers proves it holds the key
//! without being told it: a random nonce goes to `POST /prove` and must come back signed with the key. With the proof
//! comes, signed the same way, the port where that computer answers over HTTPS and the fingerprint of its certificate
//! (vision/tls.py). The request then goes there, to what presents exactly that certificate (`Pinned`), and neither the
//! key nor anything else crosses in the clear. A proof is good for a short while, then asked for again.
//!
//! A Vision from before /prove can't answer (404). It is taken on trust, over plain http as before, only until it has
//! proved itself once (proved.json in the app's config folder): after that, "I can't prove it" from its address is a no.
//! (As `Proven` in the phone apps and vision/proven.py.)

use std::collections::{HashMap, HashSet};
use std::path::PathBuf;
use std::sync::{Arc, LazyLock, Mutex};
use std::time::{Duration, Instant};

use ring::{digest, hmac, rand::SecureRandom};
use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::client::WebPkiServerVerifier;
use rustls::crypto::CryptoProvider;
use rustls::pki_types::{CertificateDer, ServerName, UnixTime};
use serde_json::{Value, json};

const GOOD_FOR: Duration = Duration::from_secs(120);

/// origin + the key's tag → until when, its HTTPS port (0: none) and that port's fingerprint.
static GOOD: LazyLock<Mutex<HashMap<String, (Instant, u16, String)>>> = LazyLock::new(Default::default);
/// host → the fingerprint its HTTPS port must present.
static PINS: LazyLock<Mutex<HashMap<String, String>>> = LazyLock::new(Default::default);
/// The tags of the keys whose computers have proved themselves, and the file that keeps them across launches.
static ONCE: LazyLock<Mutex<(HashSet<String>, Option<PathBuf>)>> = LazyLock::new(Default::default);
/// Asks for proof. It never carries a key.
static ASKS: LazyLock<reqwest::Client> = LazyLock::new(|| reqwest::Client::builder().timeout(Duration::from_secs(6)).build().unwrap_or_default());

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// Which key is held, said in place of the key: the start of its SHA-256 (devices.tag in the server).
pub fn tag(key: &str) -> String {
    hex(&digest::digest(&digest::SHA256, key.as_bytes()).as_ref()[..8])
}

fn signed(key: &str, text: &str) -> String {
    hex(hmac::sign(&hmac::Key::new(hmac::HMAC_SHA256, key.as_bytes()), text.as_bytes()).as_ref())
}

/// Compared whole, in time that doesn't depend on where they differ.
fn same(a: &str, b: &str) -> bool {
    a.len() == b.len() && a.bytes().zip(b.bytes()).fold(0, |d, (x, y)| d | (x ^ y)) == 0
}

/// A host as the pins are kept by: an address in its usual form, a name in lower case.
fn host_key(host: &str) -> String {
    let bare = host.trim_matches(['[', ']']);
    bare.parse::<std::net::IpAddr>().map_or_else(|_| bare.to_lowercase(), |ip| ip.to_string())
}

fn this_computer(host: &str) -> bool {
    host.parse::<std::net::IpAddr>().map_or(host == "localhost" || host.ends_with(".localhost"), |ip| ip.is_loopback())
}

/// Keep which computers have proved themselves in `folder`, across launches.
pub fn keep_in(folder: PathBuf) {
    let file = folder.join("proved.json");
    let known: HashSet<String> = std::fs::read_to_string(&file).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default();
    let mut once = ONCE.lock().unwrap();
    once.0.extend(known);
    once.1 = Some(file);
}

fn proved_before(tag: &str) -> bool {
    ONCE.lock().unwrap().0.contains(tag)
}

fn proves(tag: String) {
    let mut once = ONCE.lock().unwrap();
    if once.0.insert(tag) {
        if let Some(file) = &once.1 {
            let mut all: Vec<&String> = once.0.iter().collect();
            all.sort();
            let _ = std::fs::write(file, serde_json::to_vec(&all).unwrap_or_default());  // only tags: nothing of a key
        }
    }
}

fn not_proven(host: &str) -> String {
    format!("{host} didn't prove it is the paired computer, so its key wasn't sent to it.")
}

/// The address to use in place of `base` (a computer's address, without a path) for requests that carry `key`.
/// Err: why nothing is sent (it couldn't be reached, in the client's own words, or it didn't prove itself).
pub async fn route(base: &str, key: &str) -> Result<String, String> {
    route_in(base, key, true).await
}

async fn route_in(base: &str, key: &str, trust_this_computer: bool) -> Result<String, String> {
    let url = reqwest::Url::parse(base).map_err(|e| e.to_string())?;
    let host = host_key(url.host_str().ok_or("That address has no host.")?);
    if url.scheme() == "https" || (trust_this_computer && this_computer(&host)) {
        return Ok(base.to_string());
    }
    if url.scheme() != "http" || key.is_empty() {
        return Err(not_proven(&host));
    }
    let slot = format!("{host}:{} {}", url.port().unwrap_or(80), tag(key));
    let kept = GOOD.lock().unwrap().get(&slot).cloned();
    if let Some((until, port, pin)) = kept {
        if until > Instant::now() {
            return Ok(moved(&url, base, &host, port, &pin));
        }
    }
    let mut raw = [0u8; 24];
    ring::rand::SystemRandom::new().fill(&mut raw).map_err(|_| "No random numbers to be had.".to_string())?;
    let nonce = hex(&raw);
    let mut ask = url.clone();
    ask.set_path("/prove");
    ask.set_query(None);
    let resp = ASKS.post(ask).json(&json!({ "nonce": nonce, "key": tag(key) })).send().await.map_err(|e| e.to_string())?;
    let code = resp.status().as_u16();
    if code == 404 || code == 405 {
        if proved_before(&tag(key)) {
            return Err(not_proven(&host));
        }
        // On trust for as long as a proof is, so that it isn't asked again with every request.
        GOOD.lock().unwrap().insert(slot, (Instant::now() + GOOD_FOR, 0, String::new()));
        return Ok(base.to_string());
    }
    let said: Value = resp.json().await.map_err(|_| not_proven(&host))?;
    let proof = said.get("proof").and_then(Value::as_str).unwrap_or_default();
    if code != 200 || !same(proof, &signed(key, &format!("vision prove\n{nonce}"))) {
        return Err(not_proven(&host));
    }
    // Where it answers over HTTPS, which only the computer can say: signed with the key, "nowhere" included.
    let tls = said.get("tls");
    let port = tls.and_then(|t| t.get("port")).and_then(Value::as_u64).unwrap_or(0);
    let Ok(port) = u16::try_from(port) else { return Err(not_proven(&host)) };
    let pin = tls.and_then(|t| t.get("pin")).and_then(Value::as_str).unwrap_or_default().to_lowercase();
    match said.get("tls_proof").and_then(Value::as_str) {
        Some(word) if same(word, &signed(key, &format!("vision tls\n{nonce}\n{port}\n{pin}"))) => {}
        None if port == 0 => {}
        _ => return Err(not_proven(&host)),
    }
    proves(tag(key));
    GOOD.lock().unwrap().insert(slot, (Instant::now() + GOOD_FOR, port, pin.clone()));
    Ok(moved(&url, base, &host, port, &pin))
}

/// `base` at the computer's HTTPS port (`port` 0: it has none, and the address stays as it is).
fn moved(url: &reqwest::Url, base: &str, host: &str, port: u16, pin: &str) -> String {
    if port == 0 {
        return base.to_string();
    }
    PINS.lock().unwrap().insert(host.to_string(), pin.to_string());
    let mut secure = url.clone();
    let _ = secure.set_scheme("https");
    let _ = secure.set_port(Some(port));
    secure.as_str().trim_end_matches('/').to_string()
}

/// Certificates as usual, and a computer's self-made one at its own HTTPS port when, and only when, its fingerprint is
/// the one that computer signed. That the other end holds the certificate's key is checked either way.
#[derive(Debug)]
struct Pinned {
    usual: Arc<WebPkiServerVerifier>,
    provider: Arc<CryptoProvider>,
}

impl Pinned {
    fn pin_for(name: &ServerName<'_>) -> Option<String> {
        let host = match name {
            ServerName::DnsName(n) => n.as_ref().to_lowercase(),
            ServerName::IpAddress(ip) => std::net::IpAddr::from(*ip).to_string(),
            _ => return None,
        };
        PINS.lock().unwrap().get(&host).cloned()
    }
}

impl ServerCertVerifier for Pinned {
    fn verify_server_cert(
        &self,
        end_entity: &CertificateDer<'_>,
        intermediates: &[CertificateDer<'_>],
        server_name: &ServerName<'_>,
        ocsp_response: &[u8],
        now: UnixTime,
    ) -> Result<ServerCertVerified, rustls::Error> {
        let Some(pin) = Self::pin_for(server_name) else {
            return self.usual.verify_server_cert(end_entity, intermediates, server_name, ocsp_response, now);
        };
        if same(&hex(digest::digest(&digest::SHA256, end_entity.as_ref()).as_ref()), &pin) {
            Ok(ServerCertVerified::assertion())
        } else {
            Err(rustls::Error::InvalidCertificate(rustls::CertificateError::ApplicationVerificationFailure))
        }
    }

    fn verify_tls12_signature(&self, message: &[u8], cert: &CertificateDer<'_>, dss: &rustls::DigitallySignedStruct) -> Result<HandshakeSignatureValid, rustls::Error> {
        rustls::crypto::verify_tls12_signature(message, cert, dss, &self.provider.signature_verification_algorithms)
    }

    fn verify_tls13_signature(&self, message: &[u8], cert: &CertificateDer<'_>, dss: &rustls::DigitallySignedStruct) -> Result<HandshakeSignatureValid, rustls::Error> {
        rustls::crypto::verify_tls13_signature(message, cert, dss, &self.provider.signature_verification_algorithms)
    }

    fn supported_verify_schemes(&self) -> Vec<rustls::SignatureScheme> {
        self.provider.signature_verification_algorithms.supported_schemes()
    }
}

/// How every connection of the app checks who answers: for the HTTP client and for the socket.
pub fn tls_config() -> Arc<rustls::ClientConfig> {
    static CONFIG: LazyLock<Arc<rustls::ClientConfig>> = LazyLock::new(|| {
        let provider = Arc::new(rustls::crypto::ring::default_provider());
        let mut roots = rustls::RootCertStore::empty();
        roots.extend(webpki_roots::TLS_SERVER_ROOTS.iter().cloned());
        let usual = WebPkiServerVerifier::builder_with_provider(Arc::new(roots), provider.clone()).build().expect("the usual roots");
        let config = rustls::ClientConfig::builder_with_provider(provider.clone())
            .with_safe_default_protocol_versions()
            .expect("TLS 1.2 and 1.3")
            .dangerous()
            .with_custom_certificate_verifier(Arc::new(Pinned { usual, provider }))
            .with_no_client_auth();
        Arc::new(config)
    });
    CONFIG.clone()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};

    const PIN: &str = "abababababababababababababababababababababababababababababababab";

    /// What answers POST /prove, one answer per connection: `say` gets the asked body (nonce, key's tag) and gives
    /// the status and body. Returns its address and, once done, what it was asked.
    fn answers(count: usize, say: impl Fn(&Value) -> (u16, Value) + Send + 'static) -> (String, std::thread::JoinHandle<Vec<String>>) {
        let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", server.local_addr().unwrap());
        let asked = std::thread::spawn(move || {
            (0..count)
                .map(|_| {
                    let (mut socket, _) = server.accept().unwrap();
                    let (mut got, mut buf) = (Vec::new(), [0; 4096]);
                    let body = loop {
                        let n = socket.read(&mut buf).unwrap();
                        got.extend_from_slice(&buf[..n]);
                        let text = String::from_utf8_lossy(&got).into_owned();
                        let Some((head, body)) = text.split_once("\r\n\r\n") else { continue };
                        let length = head.lines().find_map(|l| l.to_lowercase().strip_prefix("content-length:").map(|v| v.trim().parse::<usize>().unwrap()));
                        if n == 0 || body.len() >= length.unwrap_or(0) {
                            break body.to_string();
                        }
                    };
                    let (code, answer) = say(&serde_json::from_str(&body).unwrap_or(Value::Null));
                    let answer = answer.to_string();
                    write!(socket, "HTTP/1.1 {code} X\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{answer}", answer.len()).unwrap();
                    String::from_utf8(got).unwrap()
                })
                .collect()
        });
        (base, asked)
    }

    /// A computer that holds `holds`, its HTTPS on `port` (0: none), saying `says` of that port on the way.
    fn computer(holds: &'static str, port: u16, says: u16, word: bool) -> impl Fn(&Value) -> (u16, Value) + Send + 'static {
        move |asked| {
            let nonce = asked["nonce"].as_str().unwrap();
            assert_eq!(asked["key"].as_str().unwrap().len(), 16, "which key, never the key");
            let mut said = json!({ "proof": signed(holds, &format!("vision prove\n{nonce}")) });
            if says != 0 {
                said["tls"] = json!({ "port": says, "pin": PIN });
            }
            if word {
                said["tls_proof"] = json!(signed(holds, &format!("vision tls\n{nonce}\n{port}\n{}", if port == 0 { "" } else { PIN })));
            }
            (200, said)
        }
    }

    fn go(base: &str, key: &str) -> Result<String, String> {
        tauri::async_runtime::block_on(route_in(base, key, false))
    }

    #[test]
    fn both_ends_sign_alike() {
        // the figures tests/test_scrub.py and tests/test_device_keys.py check of the server
        assert_eq!(signed("tok", "vision prove\nbm9uY2Utb2YtdGhpcnR5LXR3by1ieXRlcy1sb25nIQ=="), "2f280f1e1e691b0575f2b0c72a0fa0667c853ea16c0144e2b36e1166575781db");
        assert_eq!(signed("tok", &format!("vision tls\nbm9uY2Utb2YtdGhpcnR5LXR3by1ieXRlcy1sb25nIQ==\n8764\n{PIN}")), "bac5ebea71645ce1fe4a567cb7eb746f1a222e3cd2b6be997d2eb0ab876a1c66");
    }

    #[test]
    fn https_and_this_computer_need_no_proof() {
        for base in ["https://pc.tail.ts.net", "http://127.0.0.1:8765", "http://localhost:8765", "http://[::1]:8765"] {
            assert_eq!(tauri::async_runtime::block_on(route(base, "k")).unwrap(), base);
        }
    }

    #[test]
    fn a_proven_computer_is_used_over_its_own_https_and_not_asked_each_time() {
        let (base, asked) = answers(1, computer("k1", 8764, 8764, true));
        assert_eq!(go(&base, "k1").unwrap(), "https://127.0.0.1:8764");
        assert_eq!(go(&base, "k1").unwrap(), "https://127.0.0.1:8764"); // still good: the one answer was enough
        let asked = asked.join().unwrap();
        assert!(asked[0].starts_with("POST /prove ") && !asked[0].to_lowercase().contains("authorization"), "{}", asked[0]);
        assert!(proved_before(&tag("k1")));
    }

    #[test]
    fn one_without_https_keeps_its_address() {
        let (base, _) = answers(1, computer("k2", 0, 0, true));
        assert_eq!(go(&base, "k2").unwrap(), base);
    }

    #[test]
    fn the_key_stays_here_when_what_answers_is_not_the_computer() {
        for say in [computer("someone-elses", 8764, 8764, true), computer("k3", 8764, 9999, true), computer("k3", 8764, 0, true), computer("k3", 8764, 8764, false)] {
            let (base, _) = answers(1, say);
            assert!(go(&base, "k3").unwrap_err().contains("didn't prove"), "{base}");
        }
        let (base, _) = answers(1, |_| (500, Value::Null));
        assert!(go(&base, "k3").unwrap_err().contains("didn't prove"));
        let nobody = std::net::TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap(); // closed again: nothing there
        assert!(!go(&format!("http://{nobody}"), "k3").unwrap_err().contains("didn't prove")); // said as what it is
    }

    #[test]
    fn an_older_vision_is_trusted_only_until_the_computer_has_proved_itself() {
        let (old, _) = answers(1, |_| (404, json!({ "detail": "not found" })));
        assert_eq!(go(&old, "k4").unwrap(), old);
        let (now, _) = answers(1, computer("k4", 8764, 8764, true));
        assert!(go(&now, "k4").unwrap().starts_with("https://"));
        let (again, _) = answers(1, |_| (404, json!({ "detail": "not found" })));
        assert!(go(&again, "k4").unwrap_err().contains("didn't prove"));
    }

    #[test]
    fn a_computers_own_port_takes_its_certificate_and_no_other() {
        let (provider, now) = (Arc::new(rustls::crypto::ring::default_provider()), UnixTime::now());
        let usual = WebPkiServerVerifier::builder_with_provider(Arc::new(rustls::RootCertStore { roots: webpki_roots::TLS_SERVER_ROOTS.to_vec() }), provider.clone()).build().unwrap();
        let checks = Pinned { usual, provider };
        let (mine, other) = (CertificateDer::from(b"the computer's own certificate".to_vec()), CertificateDer::from(b"somebody else's".to_vec()));
        PINS.lock().unwrap().insert("192.168.7.7".into(), hex(digest::digest(&digest::SHA256, mine.as_ref()).as_ref()));
        let there = ServerName::try_from("192.168.7.7").unwrap();
        assert!(checks.verify_server_cert(&mine, &[], &there, &[], now).is_ok());
        assert!(checks.verify_server_cert(&other, &[], &there, &[], now).is_err());
        // anywhere else it is checked as usual, which this is not
        assert!(checks.verify_server_cert(&mine, &[], &ServerName::try_from("example.com").unwrap(), &[], now).is_err());
        assert!(checks.verify_server_cert(&mine, &[], &ServerName::try_from("192.168.7.8").unwrap(), &[], now).is_err());
    }

    /// Against a real `vision serve` (the harness in the repo's notes), at an address that isn't this computer's own:
    ///   VISION_TEST_SERVER=http://192.168.1.127:18765 VISION_TEST_KEY=… cargo test real_server -- --ignored
    #[test]
    #[ignore]
    fn real_server() {
        let (base, key) = (std::env::var("VISION_TEST_SERVER").unwrap(), std::env::var("VISION_TEST_KEY").unwrap());
        let way = tauri::async_runtime::block_on(route_in(&base, &key, false));
        if std::env::var("VISION_TEST_EXPECT").as_deref() == Ok("refused") {
            let client = reqwest::Client::builder().use_preconfigured_tls((*tls_config()).clone()).build().unwrap();
            let got = match way {
                Ok(way) => tauri::async_runtime::block_on(client.get(format!("{way}/health")).bearer_auth(&key).send()).map(|r| r.status().as_u16()).map_err(|e| e.to_string()),
                Err(e) => Err(e),
            };
            assert!(got.is_err(), "the key went out: {got:?}");
            return;
        }
        let way = way.unwrap();
        assert!(way.starts_with("https://"), "{way}");
        let client = reqwest::Client::builder().use_preconfigured_tls((*tls_config()).clone()).build().unwrap();
        let health = tauri::async_runtime::block_on(async { client.get(format!("{way}/health")).bearer_auth(&key).send().await.unwrap().json::<Value>().await.unwrap() });
        assert_eq!(health["type"], "health");
        // and the socket, as the window opens it
        use tokio_tungstenite::tungstenite::client::IntoClientRequest;
        let mut request = format!("wss://{}/ws", way.trim_start_matches("https://")).into_client_request().unwrap();
        request.headers_mut().insert("Authorization", format!("Bearer {key}").parse().unwrap());
        let hello = tauri::async_runtime::block_on(async {
            use futures_util::StreamExt;
            let (mut ws, _) = tokio_tungstenite::connect_async_tls_with_config(request, None, false, Some(tokio_tungstenite::Connector::Rustls(tls_config()))).await.unwrap();
            ws.next().await.unwrap().unwrap().into_text().unwrap().to_string()
        });
        assert!(hello.contains("\"hello\""), "{hello}");
    }
}
