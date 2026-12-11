import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { dayLabel, hue, initials, parseTime, plain, timeAgo, timeLeft } from "./lib";

// A fixed local "now" keeps the time-based helpers deterministic.
const NOW = new Date(2026, 5, 15, 12, 0, 0);
const ago = (ms: number) => new Date(NOW.getTime() - ms).toISOString();
const ahead = (ms: number) => new Date(NOW.getTime() + ms).toISOString();
const MIN = 60_000;
const HOUR = 60 * MIN;
const DAY = 24 * HOUR;

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
});

afterEach(() => {
  vi.useRealTimers();
});

describe("parseTime", () => {
  it("treats a timestamp without a zone as UTC", () => {
    expect(parseTime("2026-06-15T10:00:00").toISOString()).toBe("2026-06-15T10:00:00.000Z");
  });

  it("keeps an explicit zone", () => {
    expect(parseTime("2026-06-15T10:00:00+02:00").toISOString()).toBe("2026-06-15T08:00:00.000Z");
    expect(parseTime("2026-06-15T10:00:00Z").toISOString()).toBe("2026-06-15T10:00:00.000Z");
  });
});

describe("timeAgo", () => {
  it("says just now under 45 seconds", () => {
    expect(timeAgo(ago(0))).toBe("just now");
    expect(timeAgo(ago(44_000))).toBe("just now");
  });

  it("uses minutes, hours and days", () => {
    expect(timeAgo(ago(5 * MIN))).toBe("5m ago");
    expect(timeAgo(ago(3 * HOUR))).toBe("3h ago");
    expect(timeAgo(ago(2 * DAY))).toBe("2d ago");
  });

  it("switches units at the boundaries", () => {
    expect(timeAgo(ago(45_000))).toBe("1m ago");
    expect(timeAgo(ago(HOUR))).toBe("1h ago");
    expect(timeAgo(ago(DAY))).toBe("1d ago");
  });

  it("shows a date for anything a week or older", () => {
    const iso = ago(8 * DAY);
    const expected = parseTime(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
    expect(timeAgo(iso)).toBe(expected);
  });

  it("does not throw on an invalid date", () => {
    expect(() => timeAgo("not a date")).not.toThrow();
  });
});

describe("dayLabel", () => {
  it("labels today and yesterday", () => {
    expect(dayLabel(new Date(2026, 5, 15, 8, 0).toISOString())).toBe("Today");
    expect(dayLabel(new Date(2026, 5, 14, 20, 0).toISOString())).toBe("Yesterday");
  });

  it("uses the weekday and date for older days", () => {
    const iso = new Date(2026, 5, 10, 9, 0).toISOString();
    const expected = parseTime(iso).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
    expect(dayLabel(iso)).toBe(expected);
    expect(dayLabel(iso)).not.toBe("Today");
  });
});

describe("timeLeft", () => {
  it("says expired at or after the deadline", () => {
    expect(timeLeft(ago(0))).toBe("expired");
    expect(timeLeft(ago(MIN))).toBe("expired");
  });

  it("shows at least one minute", () => {
    expect(timeLeft(ahead(10_000))).toBe("1 min left");
    expect(timeLeft(ahead(25 * MIN))).toBe("25 min left");
  });

  it("shows hours and minutes under a day", () => {
    expect(timeLeft(ahead(HOUR))).toBe("1 h 0 min left");
    expect(timeLeft(ahead(2 * HOUR + 5 * MIN))).toBe("2 h 5 min left");
  });

  it("shows days from 24 hours on", () => {
    expect(timeLeft(ahead(DAY))).toBe("1 d left");
    expect(timeLeft(ahead(3 * DAY))).toBe("3 d left");
  });
});

describe("initials", () => {
  it("takes the first and last word", () => {
    expect(initials("Ada Lovelace")).toBe("AL");
    expect(initials("Ada King Lovelace")).toBe("AL");
  });

  it("handles one word, extra spaces and lower case", () => {
    expect(initials("ada")).toBe("A");
    expect(initials("  grace   hopper ")).toBe("GH");
  });

  it("falls back to ? for an empty name", () => {
    expect(initials("")).toBe("?");
    expect(initials("   ")).toBe("?");
  });
});

describe("hue", () => {
  it("is stable and within 0-359", () => {
    for (const seed of ["", "a", "alice", "Bob Smith", "x".repeat(200)]) {
      const h = hue(seed);
      expect(h).toBe(hue(seed));
      expect(h).toBeGreaterThanOrEqual(0);
      expect(h).toBeLessThan(360);
    }
  });

  it("is 0 for an empty seed and differs between seeds", () => {
    expect(hue("")).toBe(0);
    expect(hue("alice")).not.toBe(hue("bob"));
  });
});

describe("plain", () => {
  it("returns an empty string for empty input", () => {
    expect(plain("")).toBe("");
    expect(plain("   \n  ")).toBe("");
  });

  it("drops headings, emphasis, quotes and inline code markers", () => {
    expect(plain("# Title\n> quoted **bold** `code`")).toBe("Title quoted bold code");
  });

  it("keeps link and image text but drops the URL", () => {
    expect(plain("See [the docs](https://example.com) and ![a chart](c.png)")).toBe("See the docs and a chart");
  });

  it("removes fenced code blocks and list markers", () => {
    expect(plain("Intro\n```ts\nconst x = 1;\n```\n- one\n+ two")).toBe("Intro one two");
  });

  it("strips _emphasis_ but keeps snake_case identifiers", () => {
    expect(plain("an _important_ call to set_case_timing")).toBe("an important call to set_case_timing");
  });
});
