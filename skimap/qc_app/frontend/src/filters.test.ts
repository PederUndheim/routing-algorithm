import { describe, expect, it } from "vitest";
import { NO_FILTERS, applyFilters, stepFrom } from "./filters";
import type { CorridorInfo, Feedback } from "./types";

const c = (id: number, region = "Lyngen", kast: CorridorInfo["kast"] = "blue"): CorridorInfo =>
  ({ id, region, kast, bbox: [0, 0, 1, 1] });
const list = [c(1), c(2, "Tromsø", "red"), c(3), c(5, "Tromsø", "green")];
const fb: Record<number, Feedback> = {
  1: { kast: "red", note: "" }, 2: { kast: null, note: "  " }, 3: { kast: null, note: "bratt" },
};

describe("filters", () => {
  it("shows all by default", () => expect(applyFilters(list, fb, NO_FILTERS)).toHaveLength(4));
  it("by region and class", () => {
    expect(applyFilters(list, fb, { ...NO_FILTERS, region: "Tromsø" }).map((x) => x.id)).toEqual([2, 5]);
    expect(applyFilters(list, fb, { ...NO_FILTERS, kast: "blue" }).map((x) => x.id)).toEqual([1, 3]);
  });
  it("Endret klasse and Kommentar follow the user's feedback; blank notes do not count", () => {
    expect(applyFilters(list, fb, { ...NO_FILTERS, status: "class" }).map((x) => x.id)).toEqual([1]);
    expect(applyFilters(list, fb, { ...NO_FILTERS, status: "note" }).map((x) => x.id)).toEqual([3]);
  });
});

describe("stepFrom", () => {
  it("steps through the list and stops at the ends", () => {
    expect(stepFrom(list, 2, 1)).toBe(3);
    expect(stepFrom(list, 1, -1)).toBeNull();
    expect(stepFrom(list, 5, 1)).toBeNull();
  });
  it("from a corridor filtered away, goes to the nearest by number", () => {
    expect(stepFrom(list, 4, 1)).toBe(5);
    expect(stepFrom(list, 4, -1)).toBe(3);
  });
});
