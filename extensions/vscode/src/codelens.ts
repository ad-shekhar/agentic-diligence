import * as vscode from "vscode";
import { isLikelyAgentFile } from "./analyzer";
import { CachedScorecard } from "./types";

const SYMBOL_LINE_PATTERN =
  /^\s*(?:async\s+def|def|class)\s+([A-Za-z_][A-Za-z0-9_]*)|^\s*@(?:tool|mcp(?:\w*)\.tool)\b|^\s*(?:export\s+)?(?:async\s+)?(?:function|class)\s+([A-Za-z_][A-Za-z0-9_]*)/;

export class AgdScorecardCodeLensAndHover
  implements vscode.CodeLensProvider, vscode.HoverProvider
{
  private readonly _onDidChangeCodeLenses = new vscode.EventEmitter<void>();
  public readonly onDidChangeCodeLenses = this._onDidChangeCodeLenses.event;

  constructor(private readonly getScorecard: () => CachedScorecard) {}

  public refresh(): void {
    this._onDidChangeCodeLenses.fire();
  }

  private formatSummaryLine(card: CachedScorecard): string {
    if (!card.configured || card.autonomyPct === null || card.cptUsd === null) {
      return "AGD Verdict: INCONCLUSIVE — no trace configured | Autonomy: — | CPT: —";
    }
    return (
      `AGD Verdict: ${card.statusLabel} | ` +
      `Autonomy: ${card.autonomyPct.toFixed(1)}% | ` +
      `CPT: $${card.cptUsd.toFixed(4)} | ` +
      `Tool Risk: ${card.toolRiskLevel}`
    );
  }

  public provideCodeLenses(document: vscode.TextDocument): vscode.CodeLens[] {
    if (!isLikelyAgentFile(document.getText())) {
      return [];
    }

    const card = this.getScorecard();
    const lenses: vscode.CodeLens[] = [];
    const title = this.formatSummaryLine(card);

    for (let line = 0; line < document.lineCount; line++) {
      const text = document.lineAt(line).text;
      if (SYMBOL_LINE_PATTERN.test(text)) {
        const range = new vscode.Range(line, 0, line, text.length);
        lenses.push(
          new vscode.CodeLens(range, {
            title,
            tooltip: "Click to run AGD Diligence Gate and refresh scorecard",
            command: "agd.runDiligenceGate",
          })
        );
      }
    }
    return lenses;
  }

  public provideHover(
    document: vscode.TextDocument,
    position: vscode.Position
  ): vscode.Hover | undefined {
    const lineText = document.lineAt(position.line).text;
    if (!isLikelyAgentFile(document.getText()) || !SYMBOL_LINE_PATTERN.test(lineText)) {
      return undefined;
    }

    const card = this.getScorecard();
    const md = new vscode.MarkdownString();
    md.isTrusted = true;
    md.appendMarkdown("### Agentic Diligence Scorecard\n\n");

    if (!card.configured || card.autonomyPct === null || card.cptUsd === null) {
      md.appendMarkdown("- **Verdict:** `INCONCLUSIVE — no trace configured`\n");
      md.appendMarkdown("- **Autonomy:** `—` (telemetry required)\n");
      md.appendMarkdown("- **Cost Per Task (CPT):** `—` (telemetry required)\n\n");
      md.appendMarkdown("[Run Diligence Gate](command:agd.runDiligenceGate)");
      return new vscode.Hover(md);
    }

    md.appendMarkdown(`- **Verdict:** \`${card.statusLabel}\`\n`);
    md.appendMarkdown(`- **Measured Autonomy:** \`${card.autonomyPct.toFixed(1)}%\`\n`);
    md.appendMarkdown(`- **Cost Per Task (CPT):** \`$${card.cptUsd.toFixed(4)} USD\`\n`);
    md.appendMarkdown(
      `- **Tool Risk / Unconstrained:** \`${card.toolRiskLevel}\` (${card.unconstrainedTools ?? 0} unconstrained traces)\n`
    );
    md.appendMarkdown(
      `- **Claim Matrix:** ${card.claimsSummary.verified} Verified, ${card.claimsSummary.partial} Partial, ` +
        `${card.claimsSummary.contradicted} Contradicted, ${card.claimsSummary.inconclusive} Inconclusive\n`
    );
    return new vscode.Hover(md);
  }
}
