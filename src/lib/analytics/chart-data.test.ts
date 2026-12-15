import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { FrequencyBucket } from "../../types/analytics.ts";
import { addDays } from "../dates.ts";
import { describePeriod, formatPeriodLabel, axisLabelWidth, frequencyChartPoints, labelIndexes, seriesChartPoints, showBarValues } from "./chart-data.ts";

const bucket = (period_start: string, sessions: number): FrequencyBucket => ({
  period_start,
  sessions,
  training_seconds: sessions * 3600,
});

/** 12 consecutive Mondays ending 2026-12-28, like the API's default response. */
const TWELVE_WEEKS = [
  "2026-10-12", "2026-10-19", "2026-10-26", "2026-11-02", "2026-11-09", "2026-11-16",
  "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28",
].map((d, i) => bucket(d, i));

describe("formatPeriodLabel", () => {
  it("labels a week by its Monday, day first", () => {
    assert.equal(formatPeriodLabel("2026-12-28", "week"), "28 Dec");
    assert.equal(formatPeriodLabel("2026-12-07", "week"), "7 Dec");
  });

  it("crosses a month boundary", () => {
    assert.equal(formatPeriodLabel("2026-11-30", "week"), "30 Nov");
    assert.equal(formatPeriodLabel("2026-12-07", "week"), "7 Dec");
  });

  it("crosses a year boundary without showing a wrong month", () => {
    assert.equal(formatPeriodLabel("2026-12-28", "week"), "28 Dec");
    assert.equal(formatPeriodLabel("2027-01-04", "week"), "4 Jan");
  });

  it("is not shifted by daylight saving changes", () => {
    assert.equal(formatPeriodLabel("2026-03-30", "week"), "30 Mar");
    assert.equal(formatPeriodLabel("2026-10-26", "week"), "26 Oct");
  });

  it("labels months by name, adding the year only for January", () => {
    assert.equal(formatPeriodLabel("2026-11-01", "month"), "Nov");
    assert.equal(formatPeriodLabel("2026-12-01", "month"), "Dec");
    assert.equal(formatPeriodLabel("2027-01-01", "month"), "Jan 2027");
  });

  it("rejects values that are not YYYY-MM-DD dates", () => {
    for (const bad of ["", "soon", "2026-13-01", "2026-12-32", "28/12/2026", "2026-12-28T00:00:00Z"]) {
      assert.throws(() => formatPeriodLabel(bad, "week"), RangeError, JSON.stringify(bad));
    }
  });
});

describe("frequencyChartPoints", () => {
  it("keeps the newest 6 of 12 buckets, oldest first", () => {
    const points = frequencyChartPoints(TWELVE_WEEKS, "week", 6);
    assert.deepEqual(points.map((p) => p.key), [
      "2026-11-23", "2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28",
    ]);
    assert.deepEqual(points.map((p) => p.value), [6, 7, 8, 9, 10, 11]);
  });

  it("marks only the last bucket as current", () => {
    const points = frequencyChartPoints(TWELVE_WEEKS, "week", 6);
    assert.deepEqual(points.map((p) => p.isCurrent), [false, false, false, false, false, true]);
  });

  it("labels across a month and a year boundary", () => {
    const weeks = ["2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04", "2027-01-11", "2027-01-18"]
      .map((d) => bucket(d, 1));
    assert.deepEqual(frequencyChartPoints(weeks, "week", 6).map((p) => p.label), [
      "14 Dec", "21 Dec", "28 Dec", "4 Jan", "11 Jan", "18 Jan",
    ]);
  });

  it("gives screen readers the year, so the axis label is not the only date", () => {
    const [december, january] = frequencyChartPoints([bucket("2026-12-28", 2), bucket("2027-01-04", 1)], "week", 6);
    assert.equal(december.description, "Week of 28 Dec 2026: 2 sessions");
    assert.equal(january.description, "Week of 4 Jan 2027: 1 session");
  });

  it("describes empty weeks as zero sessions", () => {
    const [point] = frequencyChartPoints([bucket("2026-12-07", 0)], "week", 6);
    assert.equal(point.value, 0);
    assert.equal(point.description, "Week of 7 Dec 2026: 0 sessions");
  });

  it("describes months", () => {
    const [point] = frequencyChartPoints([bucket("2027-01-01", 5)], "month", 6);
    assert.equal(point.label, "Jan 2027");
    assert.equal(point.description, "Jan 2027: 5 sessions");
  });

  it("keeps every bucket when there are fewer than asked for", () => {
    const points = frequencyChartPoints([bucket("2026-12-21", 3), bucket("2026-12-28", 4)], "week", 6);
    assert.equal(points.length, 2);
    assert.equal(points[1].isCurrent, true);
  });

  it("returns nothing for no buckets", () => {
    assert.deepEqual(frequencyChartPoints([], "week", 6), []);
  });

  it("does not change the buckets it was given", () => {
    const input = [...TWELVE_WEEKS];
    frequencyChartPoints(input, "week", 6);
    assert.deepEqual(input, TWELVE_WEEKS);
  });

  it("rejects a bad count and a malformed date instead of rendering nonsense", () => {
    assert.throws(() => frequencyChartPoints(TWELVE_WEEKS, "week", 0), RangeError);
    assert.throws(() => frequencyChartPoints(TWELVE_WEEKS, "week", 2.5), RangeError);
    assert.throws(() => frequencyChartPoints([bucket("not-a-date", 1)], "week", 6), RangeError);
  });
});

describe("describePeriod", () => {
  it("names weeks by their Monday and months by month and year", () => {
    assert.equal(describePeriod("2026-12-28", "week"), "Week of 28 Dec 2026");
    assert.equal(describePeriod("2027-01-01", "month"), "Jan 2027");
  });

  it("refuses a malformed date", () => {
    assert.throws(() => describePeriod("2026-13-45", "week"), RangeError);
  });
});

describe("seriesChartPoints", () => {
  const fmt = (n: number) => `${n} kg`;
  const short = (n: number) => `${n}`;
  const series = (count: number) =>
    Array.from({ length: count }, (_, i) => ({ start: addDays("2026-01-05", i * 7), value: i }));

  it("describes every bar in full and marks the running period", () => {
    const points = seriesChartPoints(series(12), "week", fmt, short, "2026-03-23");
    assert.equal(points.length, 12);
    assert.equal(points[0].description, "Week of 5 Jan 2026: 0 kg");
    assert.equal(points[11].description, "Week of 23 Mar 2026: 11 kg (in progress)");
    assert.deepEqual(points.map((p) => p.isCurrent), [...Array(11).fill(false), true]);
    assert.equal(points[11].valueLabel, "11");
  });

  it("is not marked current when the series does not reach the current period", () => {
    assert.ok(seriesChartPoints(series(3), "week", fmt, short, "2026-12-14").every((p) => !p.isCurrent));
  });

  it("labels monthly bars by month, with the year in January", () => {
    const months = [
      { start: "2026-12-01", value: 1 },
      { start: "2027-01-01", value: 2 },
    ];
    const points = seriesChartPoints(months, "month", fmt, short, "2027-01-01");
    assert.deepEqual(points.map((p) => p.label), ["Dec", "Jan 2027"]);
    assert.equal(points[1].description, "Jan 2027: 2 kg (in progress)");
  });

  it("rejects a malformed period start instead of drawing it", () => {
    assert.throws(() => seriesChartPoints([{ start: "nope", value: 1 }], "week", fmt, short, "x"), RangeError);
  });
});

describe("showBarValues", () => {
  const bars = (count: number, valueLabel?: string) => Array.from({ length: count }, (_, i) => ({ value: i, valueLabel }));

  it("without a measured width, always shows values on a short series, like the dashboard's six weeks", () => {
    assert.equal(showBarValues(bars(6, "12.5k")), true);
    assert.equal(showBarValues(bars(7, "12.5k")), true);
  });

  it("without a measured width, shows only short values on a medium series", () => {
    assert.equal(showBarValues(bars(12)), true); // "0".."11"
    assert.equal(showBarValues(bars(12, "12.5k")), false);
    assert.equal(showBarValues([...bars(11), { value: 100 }]), false);
    assert.equal(showBarValues(bars(15)), false);
    assert.equal(showBarValues(bars(52)), false);
  });

  it("with a width, shows values only when the widest fits its bar", () => {
    assert.equal(showBarValues(bars(6, "12.5k"), 248), true); // 41px each, 35px needed
    assert.equal(showBarValues(bars(6, "123.5k"), 248), false); // 42px needed
    assert.equal(showBarValues(bars(12), 248), true); // 20px each, "11" needs 14
    assert.equal(showBarValues(bars(12, "12.5k"), 248), false);
    assert.equal(showBarValues(bars(12, "12.5k"), 800), true); // room on a wide screen
    assert.equal(showBarValues(bars(52), 248), false);
    assert.equal(showBarValues([], 248), false);
  });
});

describe("axisLabelWidth", () => {
  it("is the widest label times the character width", () => {
    assert.equal(axisLabelWidth([{ label: "5 Jan" }, { label: "28 Dec" }]), 36);
    assert.equal(axisLabelWidth([{ label: "Jan 2027" }]), 48);
    assert.equal(axisLabelWidth([]), 0);
  });
});

describe("labelIndexes", () => {
  const LABEL = 36; // "28 Dec"
  const GAP = 4;
  /** Box of each label as the chart draws it: flush at the ends, centred elsewhere. */
  function boxes(indexes: number[], count: number, width: number, labelPx: number) {
    const pitch = width / count;
    return indexes.map((i): [number, number] =>
      i === 0 ? [0, labelPx] : i === count - 1 ? [width - labelPx, width] : [pitch * (i + 0.5) - labelPx / 2, pitch * (i + 0.5) + labelPx / 2],
    );
  }

  it("always keeps the first and the newest, in order", () => {
    for (const count of [2, 6, 12, 24, 26, 52]) {
      for (const width of [248, 296, 600, 1000]) {
        const shown = labelIndexes(count, width, LABEL);
        assert.equal(shown[shown.length - 1], count - 1, `${count} @ ${width}`);
        assert.deepEqual(shown, [...shown].sort((a, b) => a - b));
      }
    }
  });

  it("never lets two labels touch or leave the chart, at 320px and wider", () => {
    for (const count of [6, 12, 24, 26, 52]) {
      for (const [width, labelPx] of [[248, 36], [248, 48], [296, 36], [344, 48], [800, 36], [1000, 48]] as const) {
        const shown = labelIndexes(count, width, labelPx);
        const placed = boxes(shown, count, width, labelPx);
        for (const [left, right] of placed) {
          assert.ok(left >= -0.001 && right <= width + 0.001, `${count} @ ${width}: ${left}..${right}`);
        }
        for (let n = 1; n < placed.length; n++) {
          assert.ok(placed[n][0] >= placed[n - 1][1] + GAP - 0.001, `${count} @ ${width}: overlap ${shown}`);
        }
      }
    }
  });

  it("shows every label when there is room", () => {
    assert.deepEqual(labelIndexes(6, 600, LABEL), [0, 1, 2, 3, 4, 5]);
  });

  it("thins a long series on a narrow chart but keeps several labels", () => {
    const shown = labelIndexes(52, 248, LABEL);
    assert.ok(shown.length >= 4 && shown.length < 52, String(shown));
  });

  it("drops the label before the newest rather than the newest", () => {
    // 3 bars, 100px: the last label (flush right) would touch the middle one.
    assert.deepEqual(labelIndexes(3, 100, 40), [0, 2]);
  });

  it("keeps only the newest when two labels cannot fit", () => {
    assert.deepEqual(labelIndexes(2, 60, 40), [1]);
  });

  it("copes with no bars, one bar and no measured width", () => {
    assert.deepEqual(labelIndexes(0, 248, LABEL), []);
    assert.deepEqual(labelIndexes(1, 248, LABEL), [0]);
    assert.deepEqual(labelIndexes(12, 0, LABEL), [0, 11]); // until the width is measured
  });
});
