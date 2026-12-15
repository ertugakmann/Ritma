import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { FrequencyBucket, VolumeBucket } from "../../types/analytics.ts";
import { SESSIONS, buildMetricView, frequencyViews, volumeView } from "./metric-view.ts";

// Wednesday 2026-12-16: the week of Monday 2026-12-14 is still running.
const TODAY = "2026-12-16";
const series = (...values: number[]) =>
  values.map((value, i) => ({ start: ["2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14"][4 - values.length + i], value }));

describe("buildMetricView: sessions", () => {
  const view = buildMetricView(SESSIONS, series(2, 4, 1), "week", TODAY);

  it("totals the range and reports the running week separately", () => {
    assert.equal(view.totalText, "7 sessions");
    assert.equal(view.currentText, "This week so far: 1 session");
    assert.equal(view.isEmpty, false);
  });

  it("averages complete weeks only and says how many", () => {
    assert.equal(view.averageText, "Average 3 sessions per week over the last 2 full weeks");
  });

  it("compares the last two complete weeks, not the unfinished one", () => {
    assert.equal(view.comparisonText, "Last week: 4 sessions, up 100% on the week before (2 sessions).");
    assert.equal(view.comparisonDirection, "up");
  });

  it("names the best period", () => {
    assert.equal(view.bestText, "Best week: 4 sessions, Week of 7 Dec 2026");
  });

  it("lists the weeks newest first and marks the running one", () => {
    assert.deepEqual(view.rows.map((r) => [r.label, r.valueText, r.isCurrent]), [
      ["Week of 14 Dec 2026", "1 session", true],
      ["Week of 7 Dec 2026", "4 sessions", false],
      ["Week of 30 Nov 2026", "2 sessions", false],
    ]);
    assert.equal(view.points[2].description, "Week of 14 Dec 2026: 1 session (in progress)");
  });

  it("has a sentence for screen readers", () => {
    assert.equal(view.chartLabel, "Sessions per week");
    assert.equal(view.summary, "Sessions per week: 3 weeks from Week of 30 Nov 2026 to Week of 14 Dec 2026, 7 sessions in total.");
  });
});

describe("buildMetricView: comparisons", () => {
  it("never shows a percentage of zero", () => {
    const view = buildMetricView(SESSIONS, series(0, 3, 1), "week", TODAY);
    assert.equal(view.comparisonText, "Last week: 3 sessions, up from 0 sessions the week before.");
    assert.ok(!view.comparisonText?.includes("%"));
  });

  it("reports a fall and an unchanged week", () => {
    const down = buildMetricView(SESSIONS, series(4, 1, 0), "week", TODAY);
    assert.equal(down.comparisonText, "Last week: 1 session, down 75% on the week before (4 sessions).");
    assert.equal(down.comparisonDirection, "down");
    const same = buildMetricView(SESSIONS, series(3, 3, 0), "week", TODAY);
    assert.equal(same.comparisonText, "Last week: 3 sessions, the same as the week before.");
    assert.equal(same.comparisonDirection, "same");
  });

  it("calls a change under one percent slight", () => {
    const view = buildMetricView({ ...SESSIONS, format: (n) => `${n}` }, series(1000, 1001, 0), "week", TODAY);
    assert.equal(view.comparisonText, "Last week: 1001, up slightly on the week before (1000).");
  });

  it("has no comparison until two weeks are complete", () => {
    const view = buildMetricView(SESSIONS, series(3, 1), "week", TODAY);
    assert.equal(view.comparisonText, null);
    assert.equal(view.comparisonDirection, null);
    assert.equal(view.averageText, "Average 3 sessions per week over the last 1 full week");
  });

  it("uses month wording for months, and a partial month stays out of the comparison", () => {
    const months = [
      { start: "2026-10-01", value: 8 },
      { start: "2026-11-01", value: 12 },
      { start: "2026-12-01", value: 2 },
    ];
    const view = buildMetricView(SESSIONS, months, "month", "2026-12-15");
    assert.equal(view.comparisonText, "Last month: 12 sessions, up 50% on the month before (8 sessions).");
    assert.equal(view.currentText, "This month so far: 2 sessions");
    assert.equal(view.chartLabel, "Sessions per month");
    assert.equal(view.rows[0].label, "Dec 2026");
  });

  it("marks a best period that is still running", () => {
    const view = buildMetricView(SESSIONS, series(1, 2, 5), "week", TODAY);
    assert.equal(view.bestText, "Best week: 5 sessions, Week of 14 Dec 2026 (in progress)");
  });
});

describe("buildMetricView: empty", () => {
  it("is empty when every period is zero, with no best and no spurious percentage", () => {
    const view = buildMetricView(SESSIONS, series(0, 0, 0), "week", TODAY);
    assert.equal(view.isEmpty, true);
    assert.equal(view.bestText, null);
    assert.equal(view.totalText, "0 sessions");
    assert.ok(!view.comparisonText?.includes("%"));
  });

  it("copes with no periods at all", () => {
    const view = buildMetricView(SESSIONS, [], "week", TODAY);
    assert.equal(view.isEmpty, true);
    assert.equal(view.summary, "Sessions per week: no data.");
    assert.deepEqual(view.points, []);
  });
});

const bucket = (period_start: string, sessions: number, training_seconds: number): FrequencyBucket => ({
  period_start,
  sessions,
  training_seconds,
});

describe("frequencyViews", () => {
  const buckets = [bucket("2026-11-30", 2, 7200), bucket("2026-12-07", 3, 9000), bucket("2026-12-14", 1, 3600)];

  it("builds the sessions and the training-time views from one response", () => {
    const { sessions, time } = frequencyViews(buckets, "week", TODAY);
    assert.equal(sessions.totalText, "6 sessions");
    assert.equal(time.totalText, "5 h 30 min");
    assert.equal(time.points[1].valueLabel, "2.5h");
    assert.equal(time.currentText, "This week so far: 1 h");
    assert.equal(time.averageText, "Average 2 h 15 min per week over the last 2 full weeks");
    assert.equal(time.chartLabel, "Training time per week");
  });

  it("rejects counts that cannot be right", () => {
    for (const bad of [-1, 1.5, Number.NaN]) {
      assert.throws(() => frequencyViews([bucket("2026-12-14", bad, 0)], "week", TODAY), RangeError);
      assert.throws(() => frequencyViews([bucket("2026-12-14", 0, bad)], "week", TODAY), RangeError);
    }
  });

  it("rejects a malformed date", () => {
    assert.throws(() => frequencyViews([bucket("14/12/2026", 1, 60)], "week", TODAY), RangeError);
  });
});

const vol = (period_start: string, volume_kg: string, weighted_sets = 1): VolumeBucket => ({
  period_start,
  volume_kg,
  weighted_sets,
});

describe("volumeView", () => {
  it("reads exact decimal strings and formats them with thousands separators", () => {
    const view = volumeView([vol("2026-11-30", "8000.50"), vol("2026-12-07", "12000.00"), vol("2026-12-14", "500.25")], "week", TODAY);
    assert.equal(view.totalText, "20,500.75 kg");
    assert.equal(view.points[1].valueLabel, "12k");
    assert.equal(view.points[1].description, "Week of 7 Dec 2026: 12,000 kg");
    assert.equal(view.comparisonText, "Last week: 12,000 kg, up 50% on the week before (8,000.5 kg).");
    assert.equal(view.currentText, "This week so far: 500.25 kg");
  });

  it("shows empty periods as zero without calling them a comparison", () => {
    const view = volumeView([vol("2026-12-07", "0.00", 0), vol("2026-12-14", "0.00", 0)], "week", TODAY);
    assert.equal(view.isEmpty, true);
    assert.equal(view.totalText, "0 kg");
  });

  it("refuses a volume that is not a decimal string or is negative", () => {
    assert.throws(() => volumeView([vol("2026-12-14", "lots")], "week", TODAY));
    assert.throws(() => volumeView([vol("2026-12-14", "-5.00")], "week", TODAY), RangeError);
    assert.throws(() => volumeView([{ ...vol("2026-12-14", "1.00"), volume_kg: 5 as unknown as string }], "week", TODAY));
  });
});
