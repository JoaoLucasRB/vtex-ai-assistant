import React, { useEffect, useState } from "react";

export function Disclosure({
  open,
  children,
}: {
  open: boolean;
  children: React.ReactNode;
}) {
  const [present, setPresent] = useState(open);
  useEffect(() => {
    if (open) {
      setPresent(true);
      return;
    }
    const timer = setTimeout(() => setPresent(false), 220);
    return () => clearTimeout(timer);
  }, [open]);
  return (
    <div
      className={`cai-disclosure${open ? " is-open" : ""}`}
      aria-hidden={!open}
      ref={(node) => {
        if (open) node?.removeAttribute("inert");
        else node?.setAttribute("inert", "");
      }}
    >
      <div className="cai-disclosure-inner">
        {(open || present) && children}
      </div>
    </div>
  );
}
