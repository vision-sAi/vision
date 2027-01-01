// New chats: what a chat started from this window begins with. The computer keeps these (GET/POST
// /defaults), so the phone's new chats start the same way.

import { icon } from "../icons";
import { Json, el } from "../render";
import type { Page } from "./index";
import { open } from "./index";
import { marked } from "../whenout";
import { accountName } from "../secret";
import { section, segmented, setRow } from "./ui";

export const page: Page = {
  id: "chats",
  label: "New chats",
  icon: "MessageSquare",
  build(body, host) {
    const defaultsBtn = el("button", "chip-btn bordered start-btn", "…");
    const box = section("New chats", setRow("Model & Account", "", defaultsBtn));
    body.append(box);
    const save = async (change: Json) => {
      try {
        const data = await host.http("POST", "defaults", undefined, change);
        host.defaultsChanged();
        return data;
      } catch (err) { host.toast(String(err)); return null; }
    };
    // The model and the account it runs on are one pick: the button names both, and its menu's login row lists the accounts.
    host.http("GET", "defaults").then((data: Json) => {
      const settle = () => {
        for (const tab of data.tabs ?? []) {
          tab.account = (tab.accounts ?? []).find((a: Json) => a.default) ?? tab.account;
        }
      };
      const draw = () => {
        const tab: Json | undefined = (data.tabs ?? []).find((t: Json) => (t.models ?? []).some((m: Json) => m.id === data.current));
        const a: Json | undefined = tab?.account;
        defaultsBtn.replaceChildren(el("span", "", label));
        // (No account to name, as on an older Vision: the model stands alone.)
        if (tab && a && a.kind !== "none") {
          defaultsBtn.prepend(marked(tab.provider, String(tab.tab ?? tab.provider))[0]);
          const acct = el("span", "start-acct");
          acct.append(accountName(String(a.label ?? a.id)));
          if (a.plan) acct.append(el("span", "start-plan", `· ${a.plan}`));
          defaultsBtn.append(acct);
        }
        defaultsBtn.append(icon("ChevronDown", 14));
      };
      settle();
      let label = host.modelLabel(data, data.current, data.effort);
      let saving: Promise<unknown> = Promise.resolve();  // an account on its way: a model it brings along is saved after it
      draw();
      defaultsBtn.onclick = (e) => {
        e.stopPropagation();
        host.modelMenu(defaultsBtn, data, (model) => host.http("GET", "models", { model }), async (model, effort, named) => {
          await saving;
          if (!(await save({ model, effort }))) return;
          data.current = model;
          data.effort = effort;
          label = named;
          draw();
        }, {
          can: () => true,
          pick: (provider, account) => {
            saving = host.http("POST", "accounts/default", undefined, { provider, account }).then(() => {
              const tab = (data.tabs ?? []).find((t: Json) => t.provider === provider);
              for (const a of tab?.accounts ?? []) a.default = a.id === account;
              draw();
              host.defaultsChanged();
            }).catch(async (err) => {
              host.toast(String(err));
              // Not saved: back to what the computer has.
              const kept = await host.http("GET", "defaults").catch(() => null);
              if (kept) { Object.assign(data, kept); settle(); label = host.modelLabel(data, data.current, data.effort); draw(); }
            });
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
