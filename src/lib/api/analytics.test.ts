import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it, mock } from "node:test";
import {
  getExerciseProgress,
  getPersonalRecords,
  getProgressSummary,
  getTrainingVolume,
  getTrainingVolumeByExercise,
  getWorkoutFrequency,
  getWorkoutStreak,
} from "./analytics.ts";
import { ApiError } from "./client.ts";
import type { PersonalRecordsResponse, StreakResponse } from "../../types/analytics.ts";

const original = process.env.NEXT_PUBLIC_API_URL;
const realFetch = globalThis.fetch;

/** Replaces fetch with a stub that answers every call and records them. */
function stubFetch(respond: () => Response = () => json({})) {
  const stub = mock.fn(async () => respond());
  globalThis.fetch = stub as unknown as typeof fetch;
  return {
    stub,
    /** The nth request as a URL (path + query are compared through URL, so order is irrelevant). */
    url(n = 0): URL {
      return new URL(String((stub.mock.calls[n].arguments as unknown[])[0]));
    },
    init(n = 0): RequestInit {
      return ((stub.mock.calls[n].arguments as unknown[])[1] ?? {}) as RequestInit;
    },
  };
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

function query(url: URL): Record<string, string> {
  return Object.fromEntries(url.searchParams);
}

beforeEach(() => {
  process.env.NEXT_PUBLIC_API_URL = "http://localhost:8000";
});

afterEach(() => {
  globalThis.fetch = realFetch;
  if (original === undefined) delete process.env.NEXT_PUBLIC_API_URL;
  else process.env.NEXT_PUBLIC_API_URL = original;
});

describe("endpoints without parameters", () => {
  it("getWorkoutStreak calls GET /analytics/streak with the session cookie", async () => {
    const streak: StreakResponse = {
      current_streak: 3,
      longest_streak: 9,
      streak_start_date: "2026-12-01",
      last_workout_date: null,
      tracking_since: null,
    };
    const { url, init } = stubFetch(() => json(streak));
    assert.deepEqual(await getWorkoutStreak(), streak);
    assert.equal(url().origin + url().pathname, "http://localhost:8000/analytics/streak");
    assert.equal(url().search, "");
    assert.equal(init().method, "GET");
    assert.equal(init().credentials, "include");
  });

  it("getProgressSummary calls GET /progress/summary", async () => {
    const { url } = stubFetch();
    await getProgressSummary();
    assert.equal(url().pathname, "/progress/summary");
    assert.equal(url().search, "");
  });
});

describe("getPersonalRecords", () => {
  it("sends no query by default", async () => {
    const { url } = stubFetch();
    await getPersonalRecords();
    assert.equal(url().pathname, "/progress/personal-records");
    assert.equal(url().search, "");
  });

  it("maps exerciseId to exercise_id and sends limit", async () => {
    const { url } = stubFetch();
    await getPersonalRecords({ limit: 10, exerciseId: 42 });
    assert.deepEqual(query(url()), { limit: "10", exercise_id: "42" });
  });

  it("omits undefined parameters", async () => {
    const { url } = stubFetch();
    await getPersonalRecords({ limit: undefined, exerciseId: 5 });
    assert.deepEqual(query(url()), { exercise_id: "5" });
  });

  it("returns nullable record fields as the API sent them", async () => {
    const body: PersonalRecordsResponse = {
      items: [
        {
          exercise_id: null,
          exercise_name: "Old lift",
          heaviest_weight: null,
          best_reps_at_weight: null,
          bodyweight_best_reps: { reps: 12, date: "2026-11-02" },
          estimated_1rm: null,
        },
      ],
    };
    stubFetch(() => json(body));
    const result = await getPersonalRecords();
    assert.equal(result.items[0].exercise_id, null);
    assert.equal(result.items[0].heaviest_weight, null);
    assert.equal(result.items[0].bodyweight_best_reps?.reps, 12);
  });

  it("rejects limits outside 1-100 and bad ids before sending anything", async () => {
    const { stub } = stubFetch();
    for (const limit of [0, 101, -1, 1.5, Number.NaN]) {
      await assert.rejects(async () => getPersonalRecords({ limit }), RangeError, `limit ${limit}`);
    }
    for (const exerciseId of [0, -3, 2.5, 2_147_483_648]) {
      await assert.rejects(async () => getPersonalRecords({ exerciseId }), RangeError, `id ${exerciseId}`);
    }
    assert.equal(stub.mock.callCount(), 0);
  });

  it("accepts the limits themselves", async () => {
    const { url } = stubFetch();
    await getPersonalRecords({ limit: 1 });
    await getPersonalRecords({ limit: 100, exerciseId: 2_147_483_647 });
    assert.equal(url(0).searchParams.get("limit"), "1");
    assert.equal(url(1).searchParams.get("limit"), "100");
  });
});

describe("getExerciseProgress", () => {
  it("puts the id in the path and sends from/to", async () => {
    const { url } = stubFetch();
    await getExerciseProgress(7, { from: "2026-01-01", to: "2026-06-30" });
    assert.equal(url().pathname, "/progress/exercises/7");
    assert.deepEqual(query(url()), { from: "2026-01-01", to: "2026-06-30" });
  });

  it("omits the range when not given or partly given", async () => {
    const { url } = stubFetch();
    await getExerciseProgress(7);
    await getExerciseProgress(7, { to: "2026-06-30" });
    assert.equal(url(0).search, "");
    assert.deepEqual(query(url(1)), { to: "2026-06-30" });
  });

  it("returns the from/to keys and nullable point fields untouched", async () => {
    stubFetch(() =>
      json({
        exercise_id: 7,
        exercise_name: "Squat",
        from: "2026-01-01",
        to: "2026-06-30",
        points: [
          { date: "2026-02-01", session_id: 3, top_weight: null, best_reps: 15, total_sets: 3, volume_kg: null, estimated_1rm: null },
        ],
      }),
    );
    const result = await getExerciseProgress(7);
    assert.equal(result.from, "2026-01-01");
    assert.equal(result.points[0].top_weight, null);
    assert.equal(result.points[0].volume_kg, null);
  });

  it("rejects an invalid id or date shape before sending anything", async () => {
    const { stub } = stubFetch();
    for (const id of [0, -1, 1.2, 2_147_483_648]) {
      await assert.rejects(async () => getExerciseProgress(id), RangeError);
    }
    await assert.rejects(async () => getExerciseProgress(1, { from: "01/02/2026" }), RangeError);
    await assert.rejects(async () => getExerciseProgress(1, { to: "2026-1-2" }), RangeError);
    assert.equal(stub.mock.callCount(), 0);
  });
});

describe("period endpoints", () => {
  const cases = [
    ["getWorkoutFrequency", getWorkoutFrequency, "/analytics/workout-frequency"],
    ["getTrainingVolume", getTrainingVolume, "/analytics/training-volume"],
  ] as const;

  for (const [name, fn, path] of cases) {
    it(`${name} uses ${path} with no query by default`, async () => {
      const { url } = stubFetch();
      await fn();
      assert.equal(url().pathname, path);
      assert.equal(url().search, "");
    });

    it(`${name} sends granularity, from and to`, async () => {
      const { url } = stubFetch();
      await fn({ granularity: "month", from: "2026-01-01", to: "2026-12-31" });
      assert.deepEqual(query(url()), { granularity: "month", from: "2026-01-01", to: "2026-12-31" });
    });

    it(`${name} omits undefined parameters`, async () => {
      const { url } = stubFetch();
      await fn({ granularity: "week", from: undefined, to: undefined });
      assert.deepEqual(query(url()), { granularity: "week" });
    });

    it(`${name} rejects an unknown granularity before sending`, async () => {
      const { stub } = stubFetch();
      await assert.rejects(async () => fn({ granularity: "day" as "week" }), RangeError);
      assert.equal(stub.mock.callCount(), 0);
    });
  }
});

describe("getTrainingVolumeByExercise", () => {
  it("uses /analytics/training-volume/exercises with no query by default", async () => {
    const { url } = stubFetch();
    await getTrainingVolumeByExercise();
    assert.equal(url().pathname, "/analytics/training-volume/exercises");
    assert.equal(url().search, "");
  });

  it("sends from, to and limit", async () => {
    const { url } = stubFetch();
    await getTrainingVolumeByExercise({ from: "2026-06-01", to: "2026-12-01", limit: 5 });
    assert.deepEqual(query(url()), { from: "2026-06-01", to: "2026-12-01", limit: "5" });
  });

  it("rejects a limit outside 1-100", async () => {
    const { stub } = stubFetch();
    for (const limit of [0, 101]) {
      await assert.rejects(async () => getTrainingVolumeByExercise({ limit }), RangeError);
    }
    assert.equal(stub.mock.callCount(), 0);
  });
});

describe("client behaviour", () => {
  it("passes the abort signal through to fetch", async () => {
    const { init } = stubFetch();
    const controller = new AbortController();
    await getWorkoutStreak({ signal: controller.signal });
    assert.ok(init().signal);
  });

  it("propagates an HTTP error from apiRequest as an ApiError", async () => {
    stubFetch(() => json({ detail: "Not authenticated" }, 401));
    await assert.rejects(getProgressSummary(), (error: unknown) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.kind, "http");
      assert.equal(error.status, 401);
      return true;
    });
  });

  it("propagates validation errors with their field", async () => {
    stubFetch(() =>
      json({ detail: [{ loc: ["query", "from"], msg: "from must not be after to", type: "value_error" }] }, 422),
    );
    await assert.rejects(getWorkoutFrequency({ from: "2026-12-31", to: "2026-01-01" }), (error: unknown) => {
      assert.ok(error instanceof ApiError);
      assert.deepEqual(error.fieldErrors, [{ field: "from", message: "from must not be after to" }]);
      return true;
    });
  });

  it("propagates network failures and 404s", async () => {
    globalThis.fetch = (async () => {
      throw new TypeError("fetch failed");
    }) as unknown as typeof fetch;
    await assert.rejects(getTrainingVolume(), (error: unknown) => error instanceof ApiError && error.kind === "network");

    stubFetch(() => json({ detail: "Exercise not found" }, 404));
    await assert.rejects(getExerciseProgress(99), (error: unknown) => error instanceof ApiError && error.status === 404);
  });
});
