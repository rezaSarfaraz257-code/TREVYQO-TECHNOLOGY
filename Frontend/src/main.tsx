import React from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import AppErrorBoundary from "./AppErrorBoundary";
import "./styles.css";
import "./premium.css";
import "./design-system.css";

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AppErrorBoundary><App /></AppErrorBoundary>
  </React.StrictMode>,
);
