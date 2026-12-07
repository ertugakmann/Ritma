import { Logo } from "./logo";
import { SidebarNav } from "./sidebar-nav";

export function Sidebar() {
  return (
    <aside className="fixed inset-y-0 left-0 hidden w-sidebar flex-col gap-8 border-r border-border bg-canvas px-4 py-5 lg:flex">
      <div className="px-1">
        <Logo />
      </div>
      <SidebarNav />
      <p className="mt-auto px-3 text-xs text-fg-subtle">Phase 1 · sample data</p>
    </aside>
  );
}
