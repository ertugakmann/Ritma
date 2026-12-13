import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { ProgressPoint } from "../../types/analytics.ts";
import { buildTrend, formatAxisValue, scaleX, scaleY, valueDomain, xTickIndexes, yTickValues } from "./trend.ts";

let nextId = 1;
const point = (over: Partial<ProgressPoint> = {}): ProgressPoint => ({
  date: "2026-12-07",
  session_id: nextId++,
  top_weight: "60.00",
  best_reps: 5,
  total_sets: 3,
  volume_kg: "900.00",
  estimated_1rm: null,
  ...over,
});

describe("buildTrend: metric choice", () => {
  it("charts top weight when at least one session has one", () => {
    const trend = buildTrend([point({ top_weight: null, volume_kg: null }), point({ top_weight: "62.50" })]);
    assert.equal(trend?.metric, "weight");
    assert.equal(trend?.unit, "kg");
    assert.deepEqual(trend?.points.map((p) => p.value), [62.5]);
  });

  it("counts sessions without a weight instead of plotting them as zero", () => {
    const trend = buildTrend([point({ top_weight: null }), point({ top_weight: "60.00" }), point({ top_weight: null })]);
    assert.equal(trend?.withoutWeight, 2);
    assert.equal(trend?.points.length, 1);
  });

  it("falls back to best reps when no session has a weight", () => {
    const trend = buildTrend([
      point({ top_weight: null, volume_kg: null, best_reps: 8, date: "2026-12-01" }),
      point({ top_weight: null, volume_kg: null, best_reps: 10, date: "2026-12-08" }),
    ]);
    assert.equal(trend?.metric, "reps");
    assert.equal(trend?.unit, "reps");
    assert.deepEqual(trend?.points.map((p) => p.value), [8, 10]);
    assert.deepEqual(trend?.points.map((p) => p.valueText), ["8 reps", "10 reps"]);
    assert.equal(trend?.withoutWeight, 0);
  });

  it("uses singular for one rep", () => {
    assert.equal(buildTrend([point({ top_weight: null, best_reps: 1 })])?.points[0].valueText, "1 rep");
  });

  it("returns null for an empty history", () => {
    assert.equal(buildTrend([]), null);
  });
});

describe("buildTrend: values and nulls", () => {
  it("formats weights from the API strings exactly, dropping only trailing zeros", () => {
    const [a, b] = buildTrend([point({ top_weight: "62.50" }), point({ top_weight: "80.00" })])!.points;
    assert.deepEqual([a.valueText, a.value], ["62.5 kg", 62.5]);
    assert.deepEqual([b.valueText, b.value], ["80 kg", 80]);
  });

  it("lists sets, volume and the backend's own 1RM, never recalculating them", () => {
    const [p] = buildTrend([
      point({ total_sets: 4, best_reps: 6, volume_kg: "1200.00", estimated_1rm: { value: "72.92", source_weight: "62.50", source_reps: 5, date: "2026-12-07", estimated: true } }),
    ])!.points;
    assert.deepEqual(p.extras, ["4 sets", "Most reps in a set: 6", "Volume 1,200 kg", "Estimated 1RM ≈ 72.92 kg"]);
  });

  it("labels a single-rep 1RM as the lift itself", () => {
    const [p] = buildTrend([point({ estimated_1rm: { value: "140.00", source_weight: "140.00", source_reps: 1, date: "2026-12-07", estimated: false } })])!.points;
    assert.ok(p.extras.includes("1RM 140 kg"));
  });

  it("leaves out volume and 1RM when the API sent null", () => {
    const [p] = buildTrend([point({ volume_kg: null, estimated_1rm: null, total_sets: 1 })])!.points;
    assert.deepEqual(p.extras, ["1 set", "Most reps in a set: 5"]);
  });

  it("describes each session with its year", () => {
    assert.equal(buildTrend([point({ date: "2026-12-07", top_weight: "60.00" })])!.points[0].description, "7 Dec 2026: 60 kg");
  });
});

describe("buildTrend: sessions and order", () => {
  it("keeps two sessions on the same date as two points", () => {
    const trend = buildTrend([point({ date: "2026-12-07", top_weight: "60.00" }), point({ date: "2026-12-07", top_weight: "65.00" })])!;
    assert.equal(trend.points.length, 2);
    assert.notEqual(trend.points[0].key, trend.points[1].key);
    assert.deepEqual(trend.points.map((p) => p.value), [60, 65]);
  });

  it("puts the oldest session first, even if given out of order", () => {
    const trend = buildTrend([point({ date: "2026-12-14" }), point({ date: "2026-11-30" }), point({ date: "2026-12-07" })])!;
    assert.deepEqual(trend.points.map((p) => p.date), ["2026-11-30", "2026-12-07", "2026-12-14"]);
  });

  it("keeps the given order for the same date (stable sort)", () => {
    const a = point({ date: "2026-12-07", top_weight: "50.00" });
    const b = point({ date: "2026-12-07", top_weight: "70.00" });
    const c = point({ date: "2026-12-01", top_weight: "40.00" });
    assert.deepEqual(buildTrend([a, b, c])!.points.map((p) => p.value), [40, 50, 70]);
  });

  it("orders across a year boundary", () => {
    const trend = buildTrend([point({ date: "2027-01-04" }), point({ date: "2026-12-28" })])!;
    assert.deepEqual(trend.points.map((p) => p.date), ["2026-12-28", "2027-01-04"]);
  });

  it("labels axis dates without a year inside one year, with one across a boundary", () => {
    const same = buildTrend([point({ date: "2026-11-30" }), point({ date: "2026-12-07" })])!;
    assert.deepEqual(same.points.map((p) => p.xLabel), ["30 Nov", "7 Dec"]);
    const across = buildTrend([point({ date: "2026-12-28" }), point({ date: "2027-01-04" })])!;
    assert.deepEqual(across.points.map((p) => p.xLabel), ["28 Dec 2026", "4 Jan 2027"]);
  });

  it("reports no year for a range inside one year, even when the labels are long (\"20 Sept\")", () => {
    const trend = buildTrend([point({ date: "2026-09-20" }), point({ date: "2026-09-27" }), point({ date: "2026-10-04" })])!;
    // September's abbreviation ("Sept" or "Sep") depends on the runtime's locale data, so check the shape.
    assert.ok(trend.points[0].xLabel.startsWith("20 Sep"));
    assert.ok(trend.points.every((p) => !p.xLabel.includes("2026")));
    assert.equal(trend.showYear, false);
  });

  it("reports a year only when the range crosses a year boundary", () => {
    const across = buildTrend([point({ date: "2026-12-28" }), point({ date: "2027-01-04" })])!;
    assert.equal(across.showYear, true);
    assert.deepEqual(across.points.map((p) => p.xLabel), ["28 Dec 2026", "4 Jan 2027"]);
    assert.equal(buildTrend([point({ date: "2026-01-01" }), point({ date: "2026-12-31" })])!.showYear, false);
    assert.equal(buildTrend([point({ date: "2026-12-31" })])!.showYear, false); // one session
  });

  it("handles a single session", () => {
    const trend = buildTrend([point({ top_weight: "100.00" })])!;
    assert.equal(trend.points.length, 1);
    assert.equal(trend.points[0].value, 100);
  });
});

describe("buildTrend: bad data and immutability", () => {
  it("throws for a malformed date, weight, volume or count", () => {
    assert.throws(() => buildTrend([point({ date: "garbage" })]));
    assert.throws(() => buildTrend([point({ date: "2026-13-40" })]));
    assert.throws(() => buildTrend([point({ top_weight: "heavy" })]));
    assert.throws(() => buildTrend([point({ volume_kg: "x" })]));
    assert.throws(() => buildTrend([point({ best_reps: -1 })]));
    assert.throws(() => buildTrend([point({ total_sets: 1.5 })]));
    assert.throws(() => buildTrend([point({ estimated_1rm: { value: "?", source_weight: "1.00", source_reps: 1, date: "2026-12-07", estimated: true } })]));
  });

  it("does not change its input", () => {
    const input = [point({ date: "2026-12-14" }), point({ date: "2026-12-01" })];
    const copy = JSON.parse(JSON.stringify(input));
    buildTrend(input);
    assert.deepEqual(input, copy);
  });
});

describe("valueDomain", () => {
  it("pads a rising series by 10% of its span", () => {
    const d = valueDomain([60, 70]);
    assert.ok(Math.abs(d.min - 59) < 1e-9 && Math.abs(d.max - 71) < 1e-9);
  });

  it("centres a flat series instead of dividing by zero", () => {
    assert.deepEqual(valueDomain([100]), { min: 90, max: 110 });
    assert.deepEqual(valueDomain([100, 100, 100]), { min: 90, max: 110 });
  });

  it("gives small and zero values a visible range and never goes below zero", () => {
    assert.deepEqual(valueDomain([0]), { min: 0, max: 1 });
    assert.deepEqual(valueDomain([0.5]), { min: 0, max: 1.5 });
    assert.equal(valueDomain([0.5, 0.75]).min >= 0, true);
  });

  it("rejects no values", () => {
    assert.throws(() => valueDomain([]), RangeError);
  });
});

describe("scaling", () => {
  it("maps the domain onto the plot, max at the top", () => {
    const domain = { min: 0, max: 10 };
    assert.equal(scaleY(10, domain, 12, 100), 12);
    assert.equal(scaleY(0, domain, 12, 100), 112);
    assert.equal(scaleY(5, domain, 12, 100), 62);
  });

  it("puts a flat domain in the middle", () => {
    assert.equal(scaleY(5, { min: 5, max: 5 }, 0, 100), 50);
  });

  it("spreads points evenly, and centres a single one", () => {
    assert.equal(scaleX(0, 3, 40, 200), 40);
    assert.equal(scaleX(1, 3, 40, 200), 140);
    assert.equal(scaleX(2, 3, 40, 200), 240);
    assert.equal(scaleX(0, 1, 40, 200), 140);
  });
});

describe("xTickIndexes", () => {
  it("labels the only point of a single-point chart", () => {
    assert.deepEqual(xTickIndexes(1, 250, 60), [0]);
    assert.deepEqual(xTickIndexes(0, 250, 60), []);
  });

  it("always includes the first and last point", () => {
    for (const [count, width] of [[2, 250], [10, 250], [200, 250], [200, 40]] as const) {
      const ticks = xTickIndexes(count, width, 60);
      assert.equal(ticks[0], 0);
      assert.equal(ticks[ticks.length - 1], count - 1);
    }
  });

  it("never packs labels closer than the spacing", () => {
    const count = 120, width = 254, spacing = 60;
    const ticks = xTickIndexes(count, width, spacing);
    const xs = ticks.map((i) => (i / (count - 1)) * width);
    for (let i = 1; i < xs.length; i += 1) assert.ok(xs[i] - xs[i - 1] >= spacing - 1, `${xs[i] - xs[i - 1]}`);
  });

  it("shows every point when there is room", () => {
    assert.deepEqual(xTickIndexes(4, 600, 60), [0, 1, 2, 3]);
  });

  it("keeps two labels even on a very narrow plot", () => {
    assert.deepEqual(xTickIndexes(50, 20, 60), [0, 49]);
  });
});

describe("axis labels", () => {
  it("labels the top and bottom values, or one for a flat series", () => {
    assert.deepEqual(yTickValues([60, 65, 62.5]), [65, 60]);
    assert.deepEqual(yTickValues([100, 100]), [100]);
    assert.deepEqual(yTickValues([]), []);
  });

  it("formats values without rounding or trailing zeros", () => {
    assert.equal(formatAxisValue(62.5), "62.5");
    assert.equal(formatAxisValue(1250), "1,250");
    assert.equal(formatAxisValue(0.25), "0.25");
  });
});
