import * as vscode from "vscode";
import { CachedScorecard } from "./types";

class DiligenceTreeItem extends vscode.TreeItem {
  constructor(
    label: string,
    collapsibleState: vscode.TreeItemCollapsibleState,
    public readonly children?: DiligenceTreeItem[],
    description?: string,
    tooltip?: string,
    iconId?: string,
    command?: vscode.Command
  ) {
    super(label, collapsibleState);
    this.description = description;
    this.tooltip = tooltip;
    if (iconId) {
      this.iconPath = new vscode.ThemeIcon(iconId);
    }
    if (command) {
      this.command = command;
    }
  }
}

export class AgdSidebarProvider implements vscode.TreeDataProvider<DiligenceTreeItem> {
  private readonly _onDidChangeTreeData = new vscode.EventEmitter<DiligenceTreeItem | undefined | void>();
  public readonly onDidChangeTreeData = this._onDidChangeTreeData.event;

  constructor(private readonly getScorecard: () => CachedScorecard) {}

  public refresh(): void {
    this._onDidChangeTreeData.fire();
  }

  public getTreeItem(element: DiligenceTreeItem): vscode.TreeItem {
    return element;
  }

  public getChildren(element?: DiligenceTreeItem): DiligenceTreeItem[] {
    if (element) {
      return element.children ?? [];
    }

    const card = this.getScorecard();

    const summaryItems: DiligenceTreeItem[] = [
      new DiligenceTreeItem(
        "Verdict",
        vscode.TreeItemCollapsibleState.None,
        undefined,
        card.statusLabel,
        card.updatedAt ? `Last updated: ${card.updatedAt}` : "No telemetry evaluated yet",
        card.verdict === "PASS"
          ? "pass"
          : card.verdict === "FAIL"
            ? "error"
            : "question"
      ),
      new DiligenceTreeItem(
        "Autonomy Rate",
        vscode.TreeItemCollapsibleState.None,
        undefined,
        card.autonomyPct !== null ? `${card.autonomyPct.toFixed(1)}%` : "INCONCLUSIVE",
        undefined,
        "pulse"
      ),
      new DiligenceTreeItem(
        "Cost Per Task (CPT)",
        vscode.TreeItemCollapsibleState.None,
        undefined,
        card.cptUsd !== null ? `$${card.cptUsd.toFixed(4)} USD` : "—",
        undefined,
        "credit-card"
      ),
      new DiligenceTreeItem(
        "Provider HHI",
        vscode.TreeItemCollapsibleState.None,
        undefined,
        card.hhiScore !== null ? `${card.hhiScore.toFixed(1)}` : "—",
        undefined,
        "graph"
      ),
      new DiligenceTreeItem(
        "Tool Risk",
        vscode.TreeItemCollapsibleState.None,
        undefined,
        card.toolRiskScore !== null
          ? `${card.toolRiskLevel} (${card.toolRiskScore.toFixed(1)}/100)`
          : "UNKNOWN",
        undefined,
        "shield"
      ),
    ];

    const claimNodes: DiligenceTreeItem[] =
      card.rules.length > 0
        ? card.rules.map(
            (r) =>
              new DiligenceTreeItem(
                r.claim_id,
                vscode.TreeItemCollapsibleState.None,
                undefined,
                r.verdict,
                r.verdict_reason,
                r.verdict === "VERIFIED"
                  ? "check"
                  : r.verdict === "CONTRADICTED"
                    ? "close"
                    : "warning"
              )
          )
        : [
            new DiligenceTreeItem(
              "INCONCLUSIVE",
              vscode.TreeItemCollapsibleState.None,
              undefined,
              "Run Diligence Gate with traces & claims specs",
              undefined,
              "info"
            ),
          ];

    const actions: DiligenceTreeItem[] = [
      new DiligenceTreeItem(
        "Run Diligence Gate",
        vscode.TreeItemCollapsibleState.None,
        undefined,
        "agd gate",
        "Evaluate traces against Claim-as-Code rules",
        "play",
        { command: "agd.runDiligenceGate", title: "AGD: Run Diligence Gate" }
      ),
      new DiligenceTreeItem(
        "Verify Evidence Bundle",
        vscode.TreeItemCollapsibleState.None,
        undefined,
        "agd verify",
        "Verify Ed25519 signature and SHA-256 checksums offline",
        "verified",
        { command: "agd.verifyEvidenceBundle", title: "AGD: Verify Evidence Bundle" }
      ),
      new DiligenceTreeItem(
        "Export Signed Evidence Bundle",
        vscode.TreeItemCollapsibleState.None,
        undefined,
        "agd bundle export",
        "Create Ed25519 signed .zip evidence package",
        "package",
        { command: "agd.exportSignedBundle", title: "AGD: Export Signed Evidence Bundle" }
      ),
      new DiligenceTreeItem(
        "Copy MCP Config",
        vscode.TreeItemCollapsibleState.None,
        undefined,
        "Cursor / Claude / VS Code",
        "Copy agd-mcp client JSON snippet to clipboard",
        "plug",
        { command: "agd.copyMcpConfig", title: "AGD: Copy MCP Config" }
      ),
    ];

    return [
      new DiligenceTreeItem(
        "Active Scorecard",
        vscode.TreeItemCollapsibleState.Expanded,
        summaryItems,
        card.configured ? "Live" : "Unconfigured",
        undefined,
        "dashboard"
      ),
      new DiligenceTreeItem(
        "Claim Matrix",
        vscode.TreeItemCollapsibleState.Expanded,
        claimNodes,
        `${card.claimsSummary.verified}V / ${card.claimsSummary.partial}P / ${card.claimsSummary.contradicted}C / ${card.claimsSummary.inconclusive}I`,
        undefined,
        "checklist"
      ),
      new DiligenceTreeItem(
        "Actions",
        vscode.TreeItemCollapsibleState.Expanded,
        actions,
        undefined,
        undefined,
        "tools"
      ),
    ];
  }
}
