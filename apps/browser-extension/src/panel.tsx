import React from "react";
import { createRoot } from "react-dom/client";
import { Panel } from "./AccountsPanel";
import "@catalog/ui/src/styles.css";
import "./panel.css";
createRoot(document.getElementById("root")!).render(<Panel />);
