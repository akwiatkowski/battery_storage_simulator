import { h, render } from "preact";
import { ConfigForm } from "./components/ConfigForm.jsx";

function ConfigApp() {
  return (
    <div>
      <header>
        <div class="header-left">
          <h1>Home Brain</h1>
        </div>
        <div class="header-right">
          <a href="control" class="header-link">Control</a>
          <a href="./" class="header-link">Home</a>
        </div>
      </header>
      <ConfigForm />
    </div>
  );
}

render(<ConfigApp />, document.getElementById("app"));
