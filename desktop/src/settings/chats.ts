// New chats: what a chat started from this window begins with. The computer keeps these (GET/POST
// /defaults), so the phone's new chats start the same way.

import { icon } from "../icons";
import { Json, el } from "../render";
import type { Page } from "./index";
import { marked } from "../whenout";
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
    const save = async (change: Json) => {
      try {
        const data = await host.http("POST", "defaults", undefined, change);
        host.defaultsChanged();
        return data;
      } catch (err) { host.toast(String(err)); return null; }
    };
    // The account the model runs on, a row of its own under it and a button like it: the maker's mark, the login
    // (an email keeps its first two letters and no more) and its plan. It lists the accounts of the model's provider.
    const accountBtn = el("label", "chip-btn bordered acct-start-btn");
    const accountRow = setRow("Account", "The login or key a new chat runs on.", accountBtn);
    let drawAccount = () => {};
    host.http("GET", "defaults").then((data: Json) => {
      drawAccount = () => {
        const tab: Json | undefined = (data.tabs ?? []).find((t: Json) => (t.models ?? []).some((m: Json) => m.id === data.current));
        const own: Json[] = ((tab?.accounts ?? (tab?.account ? [tab.account] : [])) as Json[]).filter((a) => a.kind !== "none");
        // (No account to name, as on an older Vision: the row isn't there.)
        if (!tab || !own.length) { accountRow.remove(); return; }
        modelRow.after(accountRow);
        const pick = el("select", "acct-start") as HTMLSelectElement;
        const on = own.find((a) => a.default)?.id ?? tab.account?.id ?? own[0].id;
        for (const a of own) {
          const who = String(a.label ?? "").includes("@") ? String(a.label).slice(0, 2) + "*********" : String(a.label ?? a.id);
          const o = el("option", "", [who, a.plan].filter(Boolean).join(" · ")) as HTMLOptionElement;
          o.value = a.id;
          o.selected = a.id === on;
          pick.append(o);
        }
        pick.disabled = own.length < 2;
        pick.onchange = async () => {
          try {
            await host.http("POST", "accounts/default", undefined, { provider: tab.provider, account: pick.value });
            for (const a of own) a.default = a.id === pick.value;
            host.defaultsChanged();
          } catch (err) { host.toast(String(err)); drawAccount(); }
        };
        accountBtn.replaceChildren(marked(tab.provider, String(tab.tab ?? tab.provider))[0], pick);
      };
      drawAccount();
      defaultsBtn.textContent = host.modelLabel(data, data.current, data.effort);
      defaultsBtn.append(icon("ChevronDown", 14));
      defaultsBtn.onclick = (e) => {
        e.stopPropagation();
        host.modelMenu(defaultsBtn, data, (model) => host.http("GET", "models", { model }), async (model, effort, label) => {
          if (!(await save({ model, effort }))) return;
          defaultsBtn.replaceChildren(document.createTextNode(label), icon("ChevronDown", 14));
          data.current = model;
          drawAccount();  // another provider's model: the row is that provider's accounts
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
