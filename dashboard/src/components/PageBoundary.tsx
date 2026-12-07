import { Component, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { currentText } from "@/lib/i18n";

/** A missing lazy chunk after publication must not take down the navigation shell. */
export class PageBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" className="space-y-3 p-6">
        <p>{currentText("This page could not load. Reload to try again.", "เปิดหน้านี้ไม่สำเร็จ ลองกดรีเฟรชใหม่อีกรอบนะครับ")}</p>
        <Button onClick={() => window.location.reload()}>{currentText("Reload page", "รีเฟรชหน้านี้")}</Button>
      </div>
    );
  }
}
