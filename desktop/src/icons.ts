// The window's icons: Lucide's, drawn at the size of the text around them.

import {
  ArrowUp, Bell, Bot, Check, ChevronDown, ChevronRight, CircleAlert, Clock, Copy, FilePen, FileText, Folder, FolderSearch,
  Globe, Lightbulb, ListTodo, Monitor, Moon, PanelLeft, Paperclip, RotateCcw, Search, Settings, Sparkles, Square, SquarePen,
  Terminal, Trash2, Volume2, Wrench, X, Plus, Activity, Play, Pencil, MessageSquare, Zap,
  Palette, Keyboard, Brain, ShieldCheck, Info, Gauge, AudioLines, Mic, MicOff, CirclePause, Image, VolumeX, History, Target,
  ChevronLeft, KeyRound, User, Workflow, Waypoints, Eye, PanelRight, ArrowLeft, ArrowRight, RotateCw, MousePointerClick,
  ExternalLink, Tablet, Smartphone, AppWindow, Hand, Ban, ChevronsUpDown, Ellipsis, Laptop, Server, House, ChevronUp, createElement,
} from "lucide";

export const ICONS = {
  ArrowUp, Bell, Bot, Check, ChevronDown, ChevronRight, CircleAlert, Clock, Copy, FilePen, FileText, Folder, FolderSearch,
  Globe, Lightbulb, ListTodo, Monitor, Moon, PanelLeft, Paperclip, RotateCcw, Search, Settings, Sparkles, Square, SquarePen,
  Terminal, Trash2, Volume2, Wrench, X, Plus, Activity, Play, Pencil, MessageSquare, Zap,
  Palette, Keyboard, Brain, ShieldCheck, Info, Gauge, AudioLines, Mic, MicOff, CirclePause, Image, VolumeX, History, Target,
  ChevronLeft, KeyRound, User, Workflow, Waypoints, Eye, PanelRight, ArrowLeft, ArrowRight, RotateCw, MousePointerClick,
  ExternalLink, Tablet, Smartphone, AppWindow, Hand, Ban, ChevronsUpDown, Ellipsis, Laptop, Server, House, ChevronUp,
};
export type IconName = keyof typeof ICONS;

export function icon(name: IconName, size = 16): SVGElement {
  const svg = createElement(ICONS[name]) as unknown as SVGElement;
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.classList.add("icon");
  return svg;
}

/** Fill every `data-icon` placeholder under `root` with its icon. */
export function placeIcons(root: ParentNode = document) {
  for (const node of root.querySelectorAll<HTMLElement>("[data-icon]")) {
    const name = node.dataset.icon as IconName;
    if (ICONS[name] && !node.querySelector("svg")) node.append(icon(name));
  }
}
