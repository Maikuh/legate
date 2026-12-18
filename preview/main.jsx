import "./steam.jsx";
import "./mock.js";
import { createRoot } from "react-dom/client";
const plugin = (await import("../dist/index.js")).default();
createRoot(document.getElementById("qam")).render(plugin.content);
