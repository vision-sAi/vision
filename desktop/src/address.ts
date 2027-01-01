// The address of what a browser tab shows: #/<computer>/<place>, `place` being "chat/<id>", "new", "activity" or "coming-up".
// After the #, so it never reaches the server or its logs. (tab.ts keeps it; browser.ts reads the computer from it.)

export interface Address { computer: string; place: string }

export function read(hash = location.hash): Address | null {
  try {
    const [start, computer, ...rest] = hash.split("/").map(decodeURIComponent);
    return start === "#" && computer && rest.join("/") ? { computer, place: rest.join("/") } : null;
  } catch { return null; }  // not one of ours
}

export const write = (a: Address) => `#/${[a.computer, ...a.place.split("/")].map(encodeURIComponent).join("/")}`;
