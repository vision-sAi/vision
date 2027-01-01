// New chats: what a chat started from this window begins with. The computer keeps these (GET/POST
// /defaults), so the phone's new chats start the same way.

import { icon } from "../icons";
import { Json, el } from "../render";
import type { Page } from "./index";
import { open } from "./index";
import { section, segmented, setRow } from "./ui";

export const page: Page = {
  id: "chats",
  label: "New chats",
  icon: "MessageSquare",
  build(body, host) {
    const defaultsBtn = el("button", "chip-btn bordered", "…");
    const modelRow = setRow("Model", "What a new chat starts on, and on which account. Open chats keep their own.", defaultsBtn);
    const box = section("New chats", modelRow);
    body.append(box);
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
        }, {
          // The account new chats start on is picked here too, in the menu's own login row: one place for both.
          can: () => true,
          pick: (provider, account) => {
            host.http("POST", "accounts/default", undefined, { provider, account }).then(() => host.defaultsChanged()).catch((err) => host.toast(String(err)));
          },
          moved: (_model, _effort, apply) => apply(),
          manage: () => open("accounts"),
          whose: "new chats",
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
