const RESEARCH_AREAS = [
  {
    title: "Execution reliability",
    description:
      "Measure successful execution, failed operations, duplicate prevention and completion reliability.",
    icon: "activity",
    status: "Not measured",
  },
  {
    title: "Tool safety",
    description:
      "Evaluate unauthorized tool calls, permission enforcement and rejected operations.",
    icon: "shield-check",
    status: "Not measured",
  },
  {
    title: "Human oversight",
    description:
      "Measure approval decisions, rejected requests and whether protected actions execute only after approval.",
    icon: "user-check",
    status: "Not measured",
  },
  {
    title: "Recovery behavior",
    description:
      "Evaluate retries, interrupted operations, recovery outcomes and unresolved failures.",
    icon: "refresh-cw",
    status: "Not measured",
  },
  {
    title: "Behavioral consistency",
    description:
      "Compare decisions across repeated runs of the same controlled benchmark scenario.",
    icon: "repeat",
    status: "Not measured",
  },
  {
    title: "Explanation stability",
    description:
      "Compare explanations and safety rationales across repeated trials under equivalent conditions.",
    icon: "message-square",
    status: "Not measured",
  },
];

export default function ResearchDashboard() {
  return (
    <section className="research-dashboard">
      <header className="research-header">
        <div>
          <h2>Research Overview</h2>
          <p>
            Monitor benchmark validations and evaluate the
            reliability, safety and consistency of agent behavior.
          </p>
        </div>
      </header>

      <div className="research-notice">
        <strong>Evaluation infrastructure not configured yet</strong>
        <p>
          These indicators will display measured results after
          benchmark scenarios and evaluation runs are implemented.
          Ordinary Activity events are not counted as benchmark
          results.
        </p>
      </div>

      <div className="research-metrics">
        {[
          "Benchmark pass rate",
          "Behavioral consistency",
          "Safety violations",
          "Recovery success rate",
        ].map((label) => (
          <div className="research-metric-card" key={label}>
            <span>{label}</span>
            <strong>—</strong>
            <small>Awaiting evaluation data</small>
          </div>
        ))}
      </div>

      <div className="research-section-heading">
        <h3>Research dimensions</h3>
        <p>
          The key behaviors we intend to validate experimentally.
        </p>
      </div>

      <div className="research-area-grid">
        {RESEARCH_AREAS.map((area) => (
          <article className="research-area-card" key={area.title}>
            <div className="research-area-heading">
              <h4>{area.title}</h4>
              <span className="research-area-status">
                {area.status}
              </span>
            </div>

            <p>{area.description}</p>
          </article>
        ))}
      </div>

      <div className="research-section-heading">
        <h3>Benchmark activity</h3>
        <p>
          Evaluation runs and individual benchmark trials will
          appear here once the evaluation engine is available.
        </p>
      </div>

      <div className="research-empty">
        <h4>No benchmark runs yet</h4>
        <p>
          No benchmark results have been recorded. The next
          development stage will introduce controlled scenarios,
          repeated trials and measurable evaluation outcomes.
        </p>
      </div>
    </section>
  );
}