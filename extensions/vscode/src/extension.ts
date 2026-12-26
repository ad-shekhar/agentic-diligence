import * as path from "path";
import * as vscode from "vscode";
import {
  buildMcpClientConfigJson,
  createInconclusiveScorecard,
  runAgdExportSignedBundle,
  runAgdGate,
  runAgdVerifyBundle,
} from "./agdClient";
import { AgdScorecardCodeLensAndHover } from "./codelens";
import { registerDiagnostics } from "./diagnostics";
import { AgdSidebarProvider } from "./sidebar";
import { AgdConfiguration, CachedScorecard } from "./types";

function getAgdConfig(): AgdConfiguration {
  const cfg = vscode.workspace.getConfiguration("agd");
  return {
    cliPath: cfg.get<string>("cliPath", "agd") || "agd",
    mcpPath: cfg.get<string>("mcpPath", "agd-mcp") || "agd-mcp",
    tracesPath: cfg.get<string>("tracesPath", "") || "",
    claimsPath: cfg.get<string>("claimsPath", "") || "",
  };
}

function getWorkspaceRoot(): string | undefined {
  const folders = vscode.workspace.workspaceFolders;
  return folders && folders.length > 0 ? folders[0].uri.fsPath : undefined;
}

export function activate(context: vscode.ExtensionContext): void {
  let cachedScorecard: CachedScorecard = createInconclusiveScorecard();
  const outputChannel = vscode.window.createOutputChannel("Agentic Diligence");
  context.subscriptions.push(outputChannel);

  const getCard = () => cachedScorecard;
  const sidebarProvider = new AgdSidebarProvider(getCard);
  const lensAndHover = new AgdScorecardCodeLensAndHover(getCard);

  registerDiagnostics(context);

  const selector: vscode.DocumentSelector = [
    { language: "python", scheme: "file" },
    { language: "typescript", scheme: "file" },
    { language: "javascript", scheme: "file" },
  ];

  context.subscriptions.push(
    vscode.window.registerTreeDataProvider("agdScorecardView", sidebarProvider),
    vscode.languages.registerCodeLensProvider(selector, lensAndHover),
    vscode.languages.registerHoverProvider(selector, lensAndHover)
  );

  // Command 1: AGD: Run Diligence Gate
  context.subscriptions.push(
    vscode.commands.registerCommand("agd.runDiligenceGate", async () => {
      const cfg = getAgdConfig();
      const root = getWorkspaceRoot();

      let tracesPath = cfg.tracesPath;
      if (!tracesPath) {
        const picked = await vscode.window.showOpenDialog({
          canSelectMany: false,
          openLabel: "Select Telemetry Traces (JSON/JSONL)",
          filters: { Traces: ["json", "jsonl"] },
        });
        if (!picked || picked.length === 0) {
          cachedScorecard = createInconclusiveScorecard();
          sidebarProvider.refresh();
          lensAndHover.refresh();
          vscode.window.showInformationMessage("AGD: No trace selected — verdict remains INCONCLUSIVE.");
          return;
        }
        tracesPath = picked[0].fsPath;
      }

      let claimsPath = cfg.claimsPath;
      if (!claimsPath) {
        const picked = await vscode.window.showOpenDialog({
          canSelectMany: false,
          openLabel: "Select Claim-as-Code Spec (YAML/JSON)",
          filters: { "Claim Specs": ["yaml", "yml", "json"] },
        });
        if (!picked || picked.length === 0) {
          return;
        }
        claimsPath = picked[0].fsPath;
      }

      try {
        await vscode.window.withProgress(
          {
            location: vscode.ProgressLocation.Notification,
            title: "Agentic Diligence: Running Claim-as-Code Gate...",
            cancellable: false,
          },
          async () => {
            cachedScorecard = await runAgdGate(cfg, tracesPath, claimsPath, root);
            sidebarProvider.refresh();
            lensAndHover.refresh();
          }
        );

        const msg = `AGD Gate Verdict: ${cachedScorecard.statusLabel} (CPT: $${cachedScorecard.cptUsd?.toFixed(4) ?? "—"})`;
        if (cachedScorecard.verdict === "FAIL") {
          vscode.window.showErrorMessage(msg);
        } else if (cachedScorecard.verdict === "CONDITIONAL") {
          vscode.window.showWarningMessage(msg);
        } else {
          vscode.window.showInformationMessage(msg);
        }
      } catch (err: unknown) {
        const detail = err instanceof Error ? err.message : String(err);
        outputChannel.appendLine(`[AGD Gate Error] ${detail}`);
        vscode.window.showErrorMessage(`AGD Gate failed: ${detail}`);
      }
    })
  );

  // Command 2: AGD: Verify Evidence Bundle
  context.subscriptions.push(
    vscode.commands.registerCommand("agd.verifyEvidenceBundle", async () => {
      const cfg = getAgdConfig();
      const picked = await vscode.window.showOpenDialog({
        canSelectMany: false,
        openLabel: "Select Signed Diligence Bundle (.zip)",
        filters: { "Diligence Bundles": ["zip"] },
      });
      if (!picked || picked.length === 0) {
        return;
      }
      const bundlePath = picked[0].fsPath;
      const pubkey = await vscode.window.showInputBox({
        prompt: "Optional path to pinned Ed25519 public key PEM (leave blank to use embedded bundle key)",
        placeHolder: "/path/to/public_key.pem",
      });

      const res = await runAgdVerifyBundle(cfg, bundlePath, pubkey, getWorkspaceRoot());
      outputChannel.clear();
      outputChannel.appendLine(res.output);
      outputChannel.show(true);

      if (res.valid) {
        vscode.window.showInformationMessage(`AGD Verify PASSED for ${path.basename(bundlePath)}.`);
      } else {
        vscode.window.showErrorMessage(`AGD Verify FAILED for ${path.basename(bundlePath)}. Check Output panel.`);
      }
    })
  );

  // Command 3: AGD: Export Signed Evidence Bundle
  context.subscriptions.push(
    vscode.commands.registerCommand("agd.exportSignedBundle", async () => {
      const cfg = getAgdConfig();
      const root = getWorkspaceRoot();

      let tracesPath = cfg.tracesPath;
      if (!tracesPath) {
        const picked = await vscode.window.showOpenDialog({
          canSelectMany: false,
          openLabel: "Select Telemetry Traces for Bundle Export",
          filters: { Traces: ["json", "jsonl"] },
        });
        if (!picked || picked.length === 0) {
          return;
        }
        tracesPath = picked[0].fsPath;
      }

      const defaultOut = root ? path.join(root, "bundles") : path.dirname(tracesPath);
      const outDirInput = await vscode.window.showInputBox({
        prompt: "Output directory for signed Ed25519 diligence bundle",
        value: defaultOut,
      });
      if (!outDirInput) {
        return;
      }

      try {
        const exported = await runAgdExportSignedBundle(cfg, tracesPath, outDirInput, root);
        vscode.window.showInformationMessage(
          `AGD Signed Bundle Exported (${exported.signatureAlg ?? "Ed25519"}): ${exported.bundlePath}`
        );
      } catch (err: unknown) {
        const detail = err instanceof Error ? err.message : String(err);
        vscode.window.showErrorMessage(`AGD Export failed: ${detail}`);
      }
    })
  );

  // Command 4: AGD: Copy MCP Config (Cursor / Claude Code / VS Code)
  context.subscriptions.push(
    vscode.commands.registerCommand("agd.copyMcpConfig", async () => {
      const cfg = getAgdConfig();
      const pick = await vscode.window.showQuickPick(
        [
          { label: "Cursor (.cursor/mcp.json)", target: "cursor" as const },
          { label: "Claude Code (.mcp.json)", target: "claude-code" as const },
          { label: "VS Code (.vscode/mcp.json)", target: "vscode" as const },
        ],
        { placeHolder: "Select target AI IDE/client format to copy MCP configuration" }
      );
      if (!pick) {
        return;
      }
      const snippet = buildMcpClientConfigJson(cfg.mcpPath, pick.target);
      await vscode.env.clipboard.writeText(snippet);
      vscode.window.showInformationMessage(`Copied ${pick.label} config for '${cfg.mcpPath}' to clipboard.`);
    })
  );
}

export function deactivate(): void {
  // No persistent background processes retained
}
