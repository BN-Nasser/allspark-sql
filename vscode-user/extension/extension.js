const vscode = require("vscode");
const { spawn } = require("child_process");

const FORMATTERS = {
  "c++": ["/opt/conda/envs/cling/bin/clang-format", "-style=Google", "--assume-filename=t.cpp"],
  cpp: ["/opt/conda/envs/cling/bin/clang-format", "-style=Google", "--assume-filename=t.cpp"],
  c: ["/opt/conda/envs/cling/bin/clang-format", "-style=Google", "--assume-filename=t.c"],
  python: ["/opt/conda/bin/black", "-"],
  sql: ["/opt/conda/bin/sqlfluff", "fix", "--dialect", "mysql", "--force", "-"],
};

function formatInContainer(languageId, text) {
  return new Promise((resolve, reject) => {
    const cmd = FORMATTERS[languageId];
    if (!cmd) return reject(new Error("No DataLab formatter for " + languageId));
    const proc = spawn("docker", ["run", "--rm", "-i", "bnnasser/datalab:latest", ...cmd]);
    let out = "", err = "";
    proc.stdout.on("data", (d) => (out += d));
    proc.stderr.on("data", (d) => (err += d));
    proc.on("error", reject);
    proc.on("close", (code) => {
      if (code === 0 && out) resolve(out);
      else reject(new Error(err || "formatter failed"));
    });
    proc.stdin.write(text);
    proc.stdin.end();
  });
}

function activate(context) {
  context.subscriptions.push(
    vscode.commands.registerCommand("datalab.formatCell", async () => {
      let doc;
      const editor = vscode.window.activeNotebookEditor;
      if (editor) doc = editor.notebook.cellAt(editor.selection.start).document;
      else if (vscode.window.activeTextEditor) doc = vscode.window.activeTextEditor.document;
      if (!doc) { vscode.window.showErrorMessage("DataLab format: no cell"); return; }
      try {
        const formatted = await formatInContainer(doc.languageId, doc.getText());
        const edit = new vscode.WorkspaceEdit();
        edit.replace(doc.uri, new vscode.Range(0, 0, doc.lineCount, 0), formatted);
        await vscode.workspace.applyEdit(edit);
      } catch (e) {
        vscode.window.showErrorMessage("DataLab format: " + e.message);
      }
    })
  );
}

module.exports = { activate, deactivate: () => {} };
