import { render } from "preact";
import "./design/tokens.css";
import "./design/ui.css";
import "./theme.css";
import { App } from "./App";

render(<App />, document.getElementById("app")!);
