// New chats: what a chat started from this window begins with. The computer keeps these (GET/POST
// /defaults), so the phone's new chats start the same way.

import { icon } from "../icons";
import { Json, el } from "../render";
import type { Page } from "./index";
import { section, segmented, setRow } from "./ui";

export const page: Page = {
  id: "chats",
  label: "New chats",
  icon: "MessageSquare",
  build(body, host) {
    const defaultsBtn = el("button", "chip-btn bordered", "…");
    const modelRow = setRow("Model", "What a new chat starts on. Open chats keep their own.", defaultsBtn);
    const box = section("New chats", modelRow);
    body.append(box);
    // Where a provider has several accounts, the one its new chats start on: a row each, under the model. An
    // email keeps its first two letters and no more, as everywhere an account is named.
    host.http("GET", "accounts").then((data: Json) => {
      const rows: HTMLElement[] = [];
      for (const p of data?.providers ?? []) {
        const own: Json[] = (p.accounts ?? []).filter((a: Json) => a.kind !== "none");
        if (own.length < 2) continue;
        const pick = el("select", "select acct-start") as HTMLSelectElement;
        for (const a of own) {
          const who = String(a.label ?? "").includes("@") ? String(a.label).slice(0, 2) + "*********" : String(a.label ?? a.id);
          const o = el("option", "", [who, a.plan].filter(Boolean).join(" · ")) as HTMLOptionElement;
          o.value = a.id;
          o.selected = !!a.default;
          pick.append(o);
        }
        pick.onchange = async () => {
          try { await host.http("POST", "accounts/default", undefined, { provider: p.provider, account: pick.value }); }
          catch (err) { host.toast(String(err)); }
        };
        rows.push(setRow(`${p.label} account`, `The one a new ${p.label} chat starts on. A chat's own is picked in its model menu.`, pick));
      }
      modelRow.after(...rows);
    }).catch(() => { /* an older Vision has no accounts to list */ });
    const save = async (change: Json) => {
      try {
        const data = await host.http("POST", "defaults", undefined, change);
        host.defaultsChanged();
        return data;
      } catch (err) { host.toast(String(err)); return null; }
    };
    host.http("GET", "defaults").then((data: Json) => {
      defaultsBtn.textContent = host.modelLabel(data, data.current, data.effort);
      defaultsBtn.append(icon("ChevronDown", 14));
      defaultsBtn.onclick = (e) => {
        e.stopPropagation();
        host.modelMenu(defaultsBtn, data, (model) => host.http("GET", "models", { model }), async (model, effort, label) => {
          if (await save({ model, effort })) defaultsBtn.replaceChildren(document.createTextNode(label), icon("ChevronDown", 14));
        });
      };
      if (data.mode === undefined) return;  // an older Vision: only the model is kept

      let workdir: string = data.workdir ?? "";
      const folderBtn = el("button", "chip-btn bordered set-folder");
      const drawFolder = (label: string) => folderBtn.replaceChildren(icon("Folder", 14), el("span", "", label), icon("ChevronDown", 14));
      drawFolder(data.folder || workdir || "Folder");
      folderBtn.title = workdir;
      folderBtn.onclick = (e) => {
        e.stopPropagation();
        host.folderMenu(folderBtn, workdir, async (path, label) => {
          const saved = await save({ workdir: path });
          if (!saved) return;
          workdir = saved.workdir ?? path;
          folderBtn.title = workdir;
          drawFolder(saved.folder || label);
        });
      };
      box.append(
        setRow("Folder", "Where a new chat works. The folder button by the message box picks another for one chat.", folderBtn),
        setRow("Mode", "Auto runs tools as it goes. Plan looks around first and asks before changing anything.",
          segmented([["auto", "Auto"], ["plan", "Plan"]], data.mode, (mode) => { save({ mode }); })),
      );
    }).catch(() => box.remove());
  },
};
