//! A chat's live preview when its Vision is on another computer (vision/preview.py). The page frames a port on
//! this computer, and every connection to it is carried to that computer's preview over its API
//! (`/previews/{id}/tunnel`): the bytes, one way and the other, as binary WebSocket frames. The preview's own
//! server answers them, so a site behaves here as it does beside a Vision on this very computer, whatever lies
//! between the two (a LAN, Tailscale, a tunnel with one HTTPS port).

use std::collections::HashMap;
use std::sync::Mutex;
use std::time::Duration;

use futures_util::{SinkExt, StreamExt};
use tauri::State;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio_tungstenite::tungstenite::client::IntoClientRequest;
use tokio_tungstenite::tungstenite::Message;

use crate::{proven, Link, Pairing};

/// The previews carried here: a preview's id, the port on this computer that answers for it, and its listener.
#[derive(Default)]
pub struct Tunnels(Mutex<HashMap<String, (u16, tauri::async_runtime::JoinHandle<()>)>>);

fn tunnel_url(base: &str, id: &str) -> String {
    let base = base.trim_end_matches('/');
    if let Some(rest) = base.strip_prefix("http://") {
        format!("ws://{rest}/previews/{id}/tunnel")
    } else if let Some(rest) = base.strip_prefix("https://") {
        format!("wss://{rest}/previews/{id}/tunnel")
    } else {
        format!("{base}/previews/{id}/tunnel")
    }
}

/// A preview's id, as Vision makes them: it goes into an address.
fn is_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 32 && id.bytes().all(|b| b.is_ascii_hexdigit())
}

/// One connection of the frame's, carried to the preview until either end hangs up.
async fn carry(mut stream: TcpStream, pairing: Pairing, id: String) {
    // The key goes only to what has proved it is that computer, over its own HTTPS port (proven.rs).
    let Ok(base) = proven::route(&pairing.url, &pairing.token).await else { return };
    let Ok(mut request) = tunnel_url(&base, &id).into_client_request() else { return };
    let Ok(key) = format!("Bearer {}", pairing.token).parse() else { return };
    request.headers_mut().insert("Authorization", key);
    let secure = Some(tokio_tungstenite::Connector::Rustls(proven::tls_config()));
    let Ok(Ok((socket, _))) = tokio::time::timeout(Duration::from_secs(15), tokio_tungstenite::connect_async_tls_with_config(request, None, false, secure)).await else { return };
    let (mut sink, mut far) = socket.split();
    let (mut read, mut write) = stream.split();
    let up = async {
        let mut buffer = vec![0u8; 64 * 1024];
        loop {
            match read.read(&mut buffer).await {
                Ok(0) | Err(_) => break,
                Ok(n) => {
                    if sink.send(Message::Binary(buffer[..n].to_vec().into())).await.is_err() {
                        break;
                    }
                }
            }
        }
        let _ = sink.close().await;
    };
    let down = async {
        while let Some(Ok(message)) = far.next().await {
            match message {
                Message::Binary(data) => {
                    if write.write_all(&data).await.is_err() {
                        break;
                    }
                }
                Message::Close(_) => break,
                _ => {}
            }
        }
        let _ = write.shutdown().await;
    };
    tokio::select! {
        _ = up => {}
        _ = down => {}
    }
}

/// Take the frame's connections as they come, each carried by itself.
async fn serve(listener: TcpListener, pairing: Pairing, id: String) {
    while let Ok((stream, _)) = listener.accept().await {
        tauri::async_runtime::spawn(carry(stream, pairing.clone(), id.clone()));
    }
}

/// The port on this computer where preview `id`, of the Vision the window talks to, answers. Asked again for the
/// same preview, the same port. Only this computer can reach it, and the preview still decides who it answers:
/// the page asks by the preview's private name.
#[tauri::command]
pub async fn preview_tunnel(link: State<'_, Link>, tunnels: State<'_, Tunnels>, id: String) -> Result<u16, String> {
    if !is_id(&id) {
        return Err("That isn't a preview.".into());
    }
    let pairing = link.pairing.lock().unwrap().clone().ok_or("Not paired.")?;
    if let Some((port, _)) = tunnels.0.lock().unwrap().get(&id) {
        return Ok(*port);
    }
    let listener = TcpListener::bind(("127.0.0.1", 0)).await.map_err(|e| format!("The preview couldn't get a port here: {e}"))?;
    let port = listener.local_addr().map_err(|e| e.to_string())?.port();
    let mut all = tunnels.0.lock().unwrap();
    if let Some((port, _)) = all.get(&id) {
        return Ok(*port); // asked twice at once: the first one's stands, and this listener goes
    }
    all.insert(id.clone(), (port, tauri::async_runtime::spawn(serve(listener, pairing, id))));
    Ok(port)
}

/// The preview has closed, or the window talks to another computer: its port here is given back.
#[tauri::command]
pub fn preview_tunnel_close(tunnels: State<'_, Tunnels>, id: String) {
    if let Some((_, listening)) = tunnels.0.lock().unwrap().remove(&id) {
        listening.abort();
    }
}

#[cfg(test)]
mod tests {
    use std::sync::Arc;

    use tokio_tungstenite::tungstenite::handshake::server::{Request, Response};

    use super::*;

    #[test]
    fn the_tunnel_is_the_previews_own_route_on_the_paired_address() {
        assert_eq!(tunnel_url("http://192.168.1.20:8765", "ab12"), "ws://192.168.1.20:8765/previews/ab12/tunnel");
        assert_eq!(tunnel_url("https://tank.example.ts.net/", "ab12"), "wss://tank.example.ts.net/previews/ab12/tunnel");
    }

    #[test]
    fn only_a_previews_id_goes_into_the_address() {
        assert!(is_id("0f3a9c1d2b4e"));
        for bad in ["", "../chats", "ab12/tunnel?x", "ab 12", &"a".repeat(33)] {
            assert!(!is_id(bad), "{bad}");
        }
    }

    /// A Vision that answers each piece it is sent backwards, and notes how it was asked.
    async fn far(asked: Arc<Mutex<(String, String)>>) -> u16 {
        let listener = TcpListener::bind(("127.0.0.1", 0)).await.unwrap();
        let port = listener.local_addr().unwrap().port();
        tauri::async_runtime::spawn(async move {
            let (stream, _) = listener.accept().await.unwrap();
            let note = move |request: &Request, response: Response| {
                let key = request.headers().get("authorization").and_then(|v| v.to_str().ok()).unwrap_or("").to_string();
                *asked.lock().unwrap() = (request.uri().path().to_string(), key);
                Ok(response)
            };
            let mut socket = tokio_tungstenite::accept_hdr_async(stream, note).await.unwrap();
            while let Some(Ok(message)) = socket.next().await {
                if let Message::Binary(data) = message {
                    let back: Vec<u8> = data.iter().rev().copied().collect();
                    socket.send(Message::Binary(back.into())).await.unwrap();
                }
            }
        });
        port
    }

    #[test]
    fn a_connection_is_carried_to_the_preview_and_back() {
        tauri::async_runtime::block_on(async {
            let asked = Arc::new(Mutex::new((String::new(), String::new())));
            let pairing = Pairing { url: format!("http://127.0.0.1:{}", far(asked.clone()).await), token: "key".into(), name: String::new(), machine: String::new() };
            let listener = TcpListener::bind(("127.0.0.1", 0)).await.unwrap();
            let port = listener.local_addr().unwrap().port();
            let listening = tauri::async_runtime::spawn(serve(listener, pairing, "ab12".into()));
            let mut page = TcpStream::connect(("127.0.0.1", port)).await.unwrap();
            page.write_all(b"GET / HTTP/1.1").await.unwrap();
            let mut answer = [0u8; 14];
            tokio::time::timeout(Duration::from_secs(10), page.read_exact(&mut answer)).await.unwrap().unwrap();
            assert_eq!(&answer, b"1.1/PTTH / TEG");
            assert_eq!(*asked.lock().unwrap(), ("/previews/ab12/tunnel".to_string(), "Bearer key".to_string()));
            listening.abort();
        });
    }
}
