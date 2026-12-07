import type { Explanation, Issue } from "../types";

const COLLAPSE_AFTER = 6;

function IssueList({ issues, showMessage }: { issues: Issue[]; showMessage: boolean }) {
  if (!showMessage) {
    return (
      <ul className="details flat">
        {issues.flatMap((i) => i.details).map((d) => (
          <li key={d}>{d}</li>
        ))}
      </ul>
    );
  }
  return (
    <ul className="issues">
      {issues.map((i, j) => (
        <li key={j}>
          {showMessage && <span className="issue-msg">{i.message}</span>}
          {i.details.length > 0 && (
            <ul className="details">
              {i.details.map((d) => (
                <li key={d}>{d}</li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  );
}

interface Props {
  explanation: Explanation;
  onFocus: (keys: Set<string>) => void;
}

export function ExplanationPanel({ explanation, onFocus }: Props) {
  return (
    <section className="explain" aria-labelledby="why-title">
      <h2 id="why-title">Why is this week impossible?</h2>
      <p className="explain-summary">{explanation.summary}</p>
      <ol className="conflicts">
        {explanation.conflicts.map((c, idx) => {
          const keys = new Set<string>();
          for (const i of c.issues) {
            if (i.employee_id != null) keys.add(`${i.employee_id}|${i.day ?? "*"}`);
          }
          return (
            <li
              key={idx}
              className="conflict"
              onMouseEnter={() => onFocus(keys)}
              onMouseLeave={() => onFocus(new Set())}
            >
              <div className="conflict-head">
                <span className={`badge badge-${c.source}`}>
                  {c.source === "precheck" ? "Not enough people" : "Rules collide"}
                </span>
                <strong>{c.summary}</strong>
              </div>
              {c.issues.length > COLLAPSE_AFTER ? (
                <>
                  <IssueList issues={c.issues.filter((i) => i.kind !== "coverage")} showMessage />
                  <details className="more">
                    <summary>
                      Show the {c.issues.filter((i) => i.kind === "coverage").length} shift requirements involved
                    </summary>
                    <IssueList issues={c.issues.filter((i) => i.kind === "coverage")} showMessage />
                  </details>
                </>
              ) : (
                (c.issues.length > 1 || c.issues[0]?.details.length > 0) && (
                  <IssueList issues={c.issues} showMessage={c.issues.length > 1} />
                )
              )}
            </li>
          );
        })}
      </ol>
      <p className="muted small">
        The grid shows a best-effort draft with the gaps marked in red. It can't be published until the conflicts are
        resolved: approve fewer requests, add a per-diem shift, move a pin, or change a rule.
      </p>
    </section>
  );
}
