import * as vscode from "vscode";
import { analyzeAgentSource } from "./analyzer";

const SUPPORTED_LANGUAGES = new Set(["python", "typescript", "javascript"]);

export function refreshDocumentDiagnostics(
  doc: vscode.TextDocument,
  collection: vscode.DiagnosticCollection
): void {
  if (!SUPPORTED_LANGUAGES.has(doc.languageId)) {
    collection.delete(doc.uri);
    return;
  }

  const findings = analyzeAgentSource(doc.getText(), doc.languageId);
  const diagnostics: vscode.Diagnostic[] = findings.map((f) => {
    const range = new vscode.Range(
      new vscode.Position(f.line, f.startColumn),
      new vscode.Position(f.line, f.endColumn)
    );
    const sev =
      f.severity === "error"
        ? vscode.DiagnosticSeverity.Error
        : vscode.DiagnosticSeverity.Warning;
    const diag = new vscode.Diagnostic(range, f.message, sev);
    diag.code = f.code;
    diag.source = "Agentic Diligence";
    return diag;
  });

  collection.set(doc.uri, diagnostics);
}

export function registerDiagnostics(context: vscode.ExtensionContext): vscode.DiagnosticCollection {
  const collection = vscode.languages.createDiagnosticCollection("agentic-diligence");
  context.subscriptions.push(collection);

  for (const doc of vscode.workspace.textDocuments) {
    refreshDocumentDiagnostics(doc, collection);
  }

  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((doc) => refreshDocumentDiagnostics(doc, collection)),
    vscode.workspace.onDidSaveTextDocument((doc) => refreshDocumentDiagnostics(doc, collection)),
    vscode.workspace.onDidChangeTextDocument((ev) => refreshDocumentDiagnostics(ev.document, collection)),
    vscode.workspace.onDidCloseTextDocument((doc) => collection.delete(doc.uri))
  );

  return collection;
}
