import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { fixture, fixtureFetch, response, type Fixture } from "./helpers";

// The live map section (CF-010 design r3). MapLibre is replaced by a stub that
// shows what it was given; the on-screen observer is controlled by the test.

vi.mock("../../src/components/MapView", () => ({
  default: (props: {
    aircraft: unknown[];
    stations: unknown[];
    radarTileUrl: string | null;
    airportLabel: string | null;
    onError: () => void;
  }) => (
    <div data-testid="map-view">
      <span data-testid="map-aircraft">{props.aircraft.length}</span>
      <span data-testid="map-stations">{props.stations.length}</span>
      <span data-testid="map-radar">{props.radarTileUrl ?? "none"}</span>
      <span data-testid="map-airport">{props.airportLabel}</span>
      <button type="button" onClick={props.onError}>
        break the map
      </button>
    </div>
  ),
}));

const NOW = new Date("2026-10-30T07:55:00Z"); // the fixtures' fetch time

let observers: {
  callback: IntersectionObserverCallback;
  element: Element | null;
}[] = [];
class FakeObserver {
  constructor(public callback: IntersectionObserverCallback) {
    observers.push(
      this as unknown as {
        callback: IntersectionObserverCallback;
        element: Element | null;
      },
    );
  }
  element: Element | null = null;
  observe(element: Element) {
    this.element = element;
  }
  disconnect() {}
  unobserve() {}
  takeRecords() {
    return [];
  }
}

async function setOnScreen(onScreen: boolean) {
  await act(async () => {
    for (const o of observers) {
      o.callback(
        [
          {
            isIntersecting: onScreen,
            target: o.element,
          } as IntersectionObserverEntry,
        ],
        o as unknown as IntersectionObserver,
      );
    }
  });
}

async function settle(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function setVisibility(state: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    get: () => state,
  });
  document.dispatchEvent(new Event("visibilitychange"));
}

type Route = Fixture | "network";
let layers: {
  aircraft: () => Route;
  nearby: () => Route;
  radar: () => Route;
  movements: () => Route;
  disruption: () => Route;
};

let conditionsFixture = "conditions-egll-severe";

function makeFetch() {
  return fixtureFetch((url) => {
    if (url.includes("/aircraft")) return layers.aircraft();
    if (url.includes("/nearby-conditions")) return layers.nearby();
    if (url.includes("/map/radar")) return layers.radar();
    if (url.includes("/movements")) return layers.movements();
    if (url.includes("/disruption")) return layers.disruption();
    if (url.includes("/forecast")) return fixture("forecast-egll-fog");
    return fixture(conditionsFixture);
  });
}

function calls(fetch: ReturnType<typeof makeFetch>, part: string) {
  return fetch.mock.calls.filter((call) => String(call[0]).includes(part))
    .length;
}

async function renderMap() {
  const fetch = makeFetch();
  vi.stubGlobal("fetch", fetch);
  render(
    <MemoryRouter initialEntries={["/airport/EGLL"]}>
      <App />
    </MemoryRouter>,
  );
  await settle();
  return fetch;
}

function section() {
  return screen.getByRole("region", { name: "Live map" });
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: false });
  vi.setSystemTime(NOW);
  setVisibility("visible");
  observers = [];
  vi.stubGlobal("IntersectionObserver", FakeObserver);
  conditionsFixture = "conditions-egll-severe";
  layers = {
    aircraft: () => fixture("aircraft-egll-available"),
    nearby: () => fixture("nearby-egll-available"),
    radar: () => fixture("radar-disabled"),
    movements: () => fixture("movements-egll-not-watched"),
    disruption: () => fixture("disruption-egll-not-watched"),
  };
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("live map: requests only while on screen and visible (M5)", () => {
  it("requests nothing until the section is near the viewport", async () => {
    const fetch = await renderMap();
    expect(calls(fetch, "/aircraft")).toBe(0);
    expect(
      within(section()).getAllByText("The map loads when you scroll to it.")
        .length,
    ).toBeGreaterThan(0);
    await setOnScreen(true);
    await settle();
    expect([
      calls(fetch, "/aircraft"),
      calls(fetch, "/nearby-conditions"),
      calls(fetch, "/map/radar"),
    ]).toEqual([1, 1, 1]);
    expect(screen.getByTestId("map-aircraft")).toHaveTextContent(/\d+/);
  });

  it("refreshes aircraft every 30 s on screen, and stops off screen or in a hidden tab", async () => {
    const fetch = await renderMap();
    await setOnScreen(true);
    await settle();
    await settle(30_000);
    expect(calls(fetch, "/aircraft")).toBe(2);
    await setOnScreen(false);
    await settle(90_000);
    expect(calls(fetch, "/aircraft")).toBe(2);
    await setOnScreen(true);
    await settle();
    expect(calls(fetch, "/aircraft")).toBe(3); // resumed: the data was old
    setVisibility("hidden");
    await settle(90_000);
    expect(calls(fetch, "/aircraft")).toBe(3);
  });

  it("defers a 503 retry while the tab is hidden, and runs it on return", async () => {
    const replies: Route[] = [
      fixture("error-503-busy"),
      fixture("aircraft-egll-available"),
    ];
    layers.aircraft = () =>
      replies.shift() ?? fixture("aircraft-egll-available");
    const fetch = await renderMap();
    await setOnScreen(true);
    await settle();
    expect(calls(fetch, "/aircraft")).toBe(1);
    setVisibility("hidden");
    await settle(20_000); // the Retry-After (13 s) passes while hidden
    expect(calls(fetch, "/aircraft")).toBe(1);
    setVisibility("visible");
    await settle();
    expect(calls(fetch, "/aircraft")).toBe(2);
  });
});

describe("live map: what's shown, and for how long", () => {
  it("drops each aircraft at its expiry, and says so when refreshes fail", async () => {
    const replies: Route[] = [fixture("aircraft-egll-available")];
    layers.aircraft = () => replies.shift() ?? "network";
    await renderMap();
    await setOnScreen(true);
    await settle();
    const before = Number(screen.getByTestId("map-aircraft").textContent);
    expect(before).toBeGreaterThan(0);
    await settle(70_000); // every position (at most 60 s old) has expired
    expect(screen.getByTestId("map-aircraft")).toHaveTextContent("0");
    expect(
      within(section()).getAllByText("Live positions couldn't be updated.")
        .length,
    ).toBeGreaterThan(0);
  });

  it("withdraws a 'no aircraft' claim after 60 s without a fresh answer", async () => {
    const replies: Route[] = [fixture("aircraft-rjbb-no-aircraft")];
    layers.aircraft = () => replies.shift() ?? "network";
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(
      within(section()).getAllByText("No aircraft reported within 25 nm.")
        .length,
    ).toBeGreaterThan(0);
    await settle(61_000);
    expect(
      within(section()).queryByText("No aircraft reported within 25 nm."),
    ).not.toBeInTheDocument();
    expect(
      within(section()).getAllByText("Live positions couldn't be updated.")
        .length,
    ).toBeGreaterThan(0);
  });

  it.each([
    [
      "aircraft-rjbb-coverage-unknown",
      "Can't confirm traffic near this airport: receivers haven't reported traffic here recently.",
    ],
    [
      "aircraft-egll-quota",
      "Live positions limit reached; try again after 00:00 UTC.",
    ],
    ["aircraft-egll-disabled", "Live positions aren't available."],
  ])("explains %s", async (name, text) => {
    layers.aircraft = () => fixture(name);
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(within(section()).getAllByText(text).length).toBeGreaterThan(0);
  });

  it("lists the same aircraft and stations for keyboard and screen-reader users (M6)", async () => {
    layers.aircraft = () => fixture("aircraft-kjfk-available");
    await renderMap();
    await setOnScreen(true);
    await settle();
    const aircraftTable = screen.getByRole("table", {
      name: /Aircraft within 25 nm \(7 not shown/,
    });
    expect(within(aircraftTable).getAllByRole("row").length - 1).toBe(
      Number(screen.getByTestId("map-aircraft").textContent),
    );
    const weather = screen.getByRole("table", {
      name: /Observed weather at nearby airports/,
    });
    expect(within(weather).getByText("EGWU")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Skip the map, go to the list" }),
    ).toHaveAttribute("href", "#map-list");
  });

  it("labels the airport's own marker with its observed index", async () => {
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(screen.getByTestId("map-airport")).toHaveTextContent(
      "EGLL · 8 Severe (observed)",
    );
  });

  it("keeps the list working when the map can't load", async () => {
    await renderMap();
    await setOnScreen(true);
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "break the map" }));
    expect(
      within(section()).getByText(/The map couldn't load/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("table", { name: /Aircraft within/ }),
    ).toBeInTheDocument();
  });
});

describe("live map: radar (M4)", () => {
  it("shows no radar control when the radar is disabled", async () => {
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(
      screen.queryByRole("checkbox", { name: /Radar/ }),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId("map-radar")).toHaveTextContent("none");
  });

  it("is off until the visitor turns it on, then hides the frame once it's stale", async () => {
    layers.radar = () => fixture("radar-available");
    await renderMap();
    await setOnScreen(true);
    await settle();
    const toggle = screen.getByRole("checkbox", { name: /Radar \(observed\)/ });
    expect(toggle).not.toBeChecked();
    expect(screen.getByTestId("map-radar")).toHaveTextContent("none"); // nothing from RainViewer yet
    fireEvent.click(toggle);
    expect(screen.getByTestId("map-radar")).toHaveTextContent(
      "https://tilecache.rainviewer.com/v2/radar/fixture0/256/{z}/{x}/{y}/2/1_0.png",
    );
    expect(
      within(section()).getByText(/coarse at this zoom/),
    ).toBeInTheDocument();
    layers.radar = () => "network";
    await settle(16 * 60_000); // past the frame's current_until (08:10)
    expect(screen.getByTestId("map-radar")).toHaveTextContent("none");
    expect(
      within(section()).getByText(/radar unavailable/),
    ).toBeInTheDocument();
  });

  it("shows nothing from an invalid radar index", async () => {
    layers.radar = () => fixture("radar-invalid-index");
    await renderMap();
    await setOnScreen(true);
    await settle();
    fireEvent.click(screen.getByRole("checkbox", { name: /Radar/ }));
    expect(screen.getByTestId("map-radar")).toHaveTextContent("none");
  });
});

describe("live map: review round 1 fixes (CF-010)", () => {
  it("keeps the map mounted after scrolling away (no re-download)", async () => {
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(screen.getByTestId("map-view")).toBeInTheDocument();
    await setOnScreen(false);
    await settle();
    expect(screen.getByTestId("map-view")).toBeInTheDocument();
  });

  it("announces state changes only, not the ticking update age", async () => {
    await renderMap();
    await setOnScreen(true);
    await settle(10_000);
    const live = within(section()).getAllByRole("status");
    expect(live.some((el) => /updated/.test(el.textContent ?? ""))).toBe(false);
    expect(
      within(section()).getByText(/updated \d+ s ago/),
    ).toBeInTheDocument();
  });

  it("never scores the airport on the map from a report that is too old", async () => {
    conditionsFixture = "conditions-egll-too-old";
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(screen.getByTestId("map-airport")).toHaveTextContent(
      /^EGLL · old report$/,
    ); // no score, and why
  });

  it("removes each later aircraft exactly at its own expiry", async () => {
    const body = fixture("aircraft-kjfk-available").body as {
      aircraft: { expires_at: string }[];
    };
    const expiries = [
      ...new Set(body.aircraft.map((a) => Date.parse(a.expires_at))),
    ].sort((x, y) => x - y);
    const second = expiries[1]!;
    const replies: Route[] = [fixture("aircraft-kjfk-available")];
    layers.aircraft = () => replies.shift() ?? "network";
    await renderMap();
    await setOnScreen(true);
    await settle();
    await settle(second - Date.now() + 1); // just past the second-earliest expiry
    const left = body.aircraft.filter(
      (a) => Date.parse(a.expires_at) > Date.now(),
    ).length;
    expect(screen.getByTestId("map-aircraft")).toHaveTextContent(String(left));
  });

  it("says nearby reports are out of date, not that there are no stations", async () => {
    const replies: Route[] = [fixture("nearby-egll-available")];
    layers.nearby = () => replies.shift() ?? "network";
    await renderMap();
    await setOnScreen(true);
    await settle();
    await settle(4 * 60 * 60_000); // every report is past its stale_until
    const weather = screen.getByRole("table", {
      name: /Observed weather at nearby airports/,
    });
    expect(
      within(weather).getByText("Nearby reports are out of date."),
    ).toBeInTheDocument();
    expect(
      within(weather).queryByText("No nearby reporting stations."),
    ).not.toBeInTheDocument();
  });

  it("refreshes nearby weather too with Refresh map", async () => {
    const fetch = await renderMap();
    await setOnScreen(true);
    await settle(31_000);
    const before = calls(fetch, "/nearby-conditions");
    fireEvent.click(screen.getByRole("button", { name: "Refresh map" }));
    await settle();
    expect(calls(fetch, "/nearby-conditions")).toBe(before + 1);
  });

  it("names RainViewer in the privacy note when radar tiles load", async () => {
    layers.radar = () => fixture("radar-available");
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(
      within(section()).queryByText(/radar tiles from RainViewer/),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: /Radar/ }));
    expect(
      within(section()).getByText(/radar tiles from RainViewer/),
    ).toBeInTheDocument();
    expect(
      within(section()).getByRole("link", { name: "Radar © RainViewer" }),
    ).toHaveAttribute("href", "https://www.rainviewer.com");
  });
});

describe("live map: review round 2 fixes (CF-010)", () => {
  it("says in text whether each target is an aircraft or unclassified", async () => {
    layers.aircraft = () => fixture("aircraft-kjfk-available");
    await renderMap();
    await setOnScreen(true);
    await settle();
    const table = screen.getByRole("table", { name: /Aircraft within 25 nm/ });
    expect(
      within(table).getByRole("columnheader", { name: "Type" }),
    ).toBeInTheDocument();
    expect(within(table).getAllByText("Aircraft").length).toBeGreaterThan(0);
    expect(
      within(table).getAllByText("Unclassified target").length,
    ).toBeGreaterThan(0);
  });

  it("refreshes nearby weather on every permitted Refresh map click", async () => {
    const fetch = await renderMap();
    await setOnScreen(true);
    await settle(31_000);
    const button = screen.getByRole("button", { name: "Refresh map" });
    fireEvent.click(button);
    await settle(31_000); // past the 30 s cooldown, before the 60 s default
    const before = calls(fetch, "/nearby-conditions");
    fireEvent.click(button);
    await settle();
    expect(calls(fetch, "/nearby-conditions")).toBe(before + 1);
  });
});

describe("live map: delay light (CF-012)", () => {
  function light() {
    return within(section()).getByRole("region", {
      name: /signs of delays|Not watched|Can't see/,
    });
  }

  async function show(name: string) {
    layers.disruption = () => fixture(name);
    const fetch = await renderMap();
    await setOnScreen(true);
    await settle();
    return fetch;
  }

  it("shows a red light with its score and the signs behind it", async () => {
    await show("disruption-kjfk-red");
    expect(light()).toHaveAccessibleName(/^Significant signs of delays/);
    expect(light()).toHaveTextContent("score 5");
    expect(light()).toHaveTextContent(
      /2 aircraft circling nearby in the last 20 min \(\+1\)/,
    );
    expect(light()).toHaveTextContent(
      /taxi-out about 28 min over 3 departures in the last 30 min \(\+1\)/,
    );
    expect(light()).toHaveTextContent(
      /FAA: ground stop \(until 9:45 am EST\) \(\+3\)/,
    );
    expect(light()).toHaveTextContent(
      "Watched the last 60 min without a break.",
    );
    expect(light()).toHaveTextContent("Not an official delay forecast.");
  });

  it("is green only with a score of 0, and lists what it couldn't measure", async () => {
    await show("disruption-rksi-green");
    expect(light()).toHaveAccessibleName(/^No signs of delays/);
    expect(light()).toHaveTextContent("score 0");
    expect(light()).toHaveTextContent(
      "Not measurable here now: taxi-out, traffic level.",
    );
  });

  it("is grey without a score when not watched, and still shows an FAA stop as text", async () => {
    await show("disruption-kjfk-grey-faa");
    expect(light()).toHaveAccessibleName(/^Not watched long enough/);
    expect(light()).not.toHaveTextContent(/score/);
    expect(light()).toHaveTextContent("FAA: ground stop (until 9:45 am EST).");
    expect(light()).toHaveTextContent(
      "Signs are read only while this map is open.",
    );
  });

  it("stops showing an old light when refreshes fail", async () => {
    const replies: Route[] = [fixture("disruption-rksi-green")];
    layers.disruption = () => replies.shift() ?? "network";
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(light()).toHaveAccessibleName(/^No signs of delays/);
    await settle(60_000);
    expect(
      within(section()).getByRole("region", {
        name: "Delay light out of date",
      }),
    ).toBeInTheDocument();
    expect(within(section()).queryByText(/No signs of delays/)).toBeNull();
  });

  it("stops showing a light whose reading is over 90 s old", async () => {
    layers.disruption = () => fixture("disruption-rksi-green");
    await renderMap();
    await setOnScreen(true);
    await settle(95_000); // refreshes succeed but keep the old as_of
    expect(
      within(section()).getByRole("region", {
        name: "Delay light out of date",
      }),
    ).toBeInTheDocument();
  });

  it("never says it predicts delays", async () => {
    await show("disruption-kjfk-red");
    expect(within(section()).queryByText(/predict/i)).toBeNull();
  });

  it("says so when the light can't be loaded", async () => {
    layers.disruption = () => "network";
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(
      within(section()).getByText("The delay light couldn't be loaded."),
    ).toBeInTheDocument();
  });

  it("requests the light only while the map section is on screen", async () => {
    const fetch = await renderMap();
    expect(calls(fetch, "/disruption")).toBe(0);
    await setOnScreen(true);
    await settle();
    expect(calls(fetch, "/disruption")).toBe(1);
  });
});

describe("live map: recent movements (CF-011)", () => {
  function movementsTable() {
    return screen.getByRole("table", { name: /Recent movements/ });
  }

  it("lists detected movements newest first, labelled observed or estimated in text", async () => {
    layers.movements = () => fixture("movements-rksi-mixed");
    await renderMap();
    await setOnScreen(true);
    await settle();
    const rows = within(movementsTable()).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(19);
    expect(rows[0]).toHaveTextContent("Arrival");
    expect(rows[0]).toHaveTextContent("JNA480");
    // Local airport time and UTC, both labelled (spec §1).
    expect(rows[0]).toHaveTextContent("07:54 local (07:54 UTC)");
    expect(
      within(movementsTable()).getAllByText(
        /^Estimated \(the moment itself wasn.t seen\)$/,
      ).length,
    ).toBe(18);
    expect(
      within(movementsTable()).getAllByText(
        /^Observed \(seen on the ground and in the air\)$/,
      ).length,
    ).toBe(1);
    expect(
      within(section()).getByText(/not an official departures board/),
    ).toBeInTheDocument();
  });

  it("shows the whole time range of an estimated movement bridged across a gap", async () => {
    layers.movements = () => fixture("movements-rksi-mixed");
    await renderMap();
    await setOnScreen(true);
    await settle();
    const row = within(movementsTable()).getByText("KAL9313").closest("tr");
    expect(row).toHaveTextContent(
      /between 07:42 .*\(07:42 UTC\) and 07:52 .*\(07:52 UTC\)/,
    );
    const short = within(movementsTable()).getByText("JNA480").closest("tr");
    expect(short).not.toHaveTextContent(/between/);
  });

  it("says the list isn't complete, claims no validation, and shows when it watched", async () => {
    layers.movements = () => fixture("movements-rksi-mixed");
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(movementsTable()).toHaveAccessibleName(/not a complete list/);
    expect(within(section()).queryByText(/experimental|validated/i)).toBeNull();
    expect(
      within(section()).getByText(
        /Watched .*–.*\. Movements outside these times aren't known, though an estimated one can span a gap of up to 10 minutes\./,
      ),
    ).toBeInTheDocument();
  });

  it("explains an unwatched airport without claiming anything about traffic", async () => {
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(
      within(movementsTable()).getByText(
        "No movements yet: they're detected only while this map is open.",
      ),
    ).toBeInTheDocument();
  });

  it("drops movements 6 hours after they happened, even when refreshes fail", async () => {
    const replies: Route[] = [fixture("movements-rksi-mixed")];
    layers.movements = () => replies.shift() ?? "network";
    await renderMap();
    await setOnScreen(true);
    await settle();
    expect(within(movementsTable()).getAllByRole("row")).toHaveLength(20);
    await settle(6 * 60 * 60_000 + 60_000);
    expect(
      within(movementsTable()).queryByText("JJA8906"),
    ).not.toBeInTheDocument();
    expect(within(movementsTable()).getAllByRole("row")).toHaveLength(2);
  });

  it("requests movements only while the map section is on screen", async () => {
    const fetch = await renderMap();
    expect(calls(fetch, "/movements")).toBe(0);
    await setOnScreen(true);
    await settle();
    expect(calls(fetch, "/movements")).toBe(1);
    await setOnScreen(false);
    await settle(5 * 60_000);
    expect(calls(fetch, "/movements")).toBe(1);
  });
});

describe("live map: movements states and labels (CF-011)", () => {
  function variant(patch: Record<string, unknown>) {
    const f = fixture("movements-rksi-mixed");
    return { ...f, body: { ...(f.body as object), ...patch } } as typeof f;
  }
  function movementsTable() {
    return screen.getByRole("table", { name: /Recent movements/ });
  }
  async function show(route: Route) {
    layers.movements = () => route;
    await renderMap();
    await setOnScreen(true);
    await settle();
  }

  it("says only estimated movements are possible where the ground isn't seen", async () => {
    const f = fixture("movements-rksi-mixed");
    const body = f.body as { movements: { method: string }[] };
    await show(
      variant({
        coverage_mode: "airborne_only",
        movements: body.movements.filter((m) => m.method === "inferred"),
      }),
    );
    expect(
      within(section()).getByText(/Only estimated movements here/),
    ).toBeInTheDocument();
    expect(within(movementsTable()).queryByText(/^Observed/)).toBeNull();
  });

  it("says why each watched window ended", async () => {
    await show(
      variant({
        watched: [
          {
            from: "2026-10-30T07:00:00Z",
            to: "2026-10-30T07:10:00Z",
            ended_by: "quota_exhausted",
          },
          {
            from: "2026-10-30T07:39:12Z",
            to: "2026-10-30T07:54:03Z",
            ended_by: null,
          },
        ],
      }),
    );
    expect(
      within(section()).getByText(
        /07:00–07:10 \(ended by the request limit\), 07:39–07:54\./,
      ),
    ).toBeInTheDocument();
  });

  it("explains airborne-only coverage", async () => {
    await show(variant({ coverage_mode: "airborne_only" }));
    expect(
      within(section()).getByText(/receivers don't see aircraft on the ground/),
    ).toBeInTheDocument();
  });

  it("says it can't detect movements when there's no recent receiver data", async () => {
    await show(
      variant({
        movements: [],
        coverage_mode: "unknown",
        coverage_reason: "no_recent_data",
      }),
    );
    expect(
      within(movementsTable()).getByText(
        "Can't detect movements here right now: no recent receiver data near this airport.",
      ),
    ).toBeInTheDocument();
  });

  it("says movements aren't available when the store is down", async () => {
    await show(
      variant({
        movements: [],
        watched: [],
        data_status: "unavailable",
        unavailable_reason: "store_unavailable",
      }),
    );
    expect(
      within(movementsTable()).getByText(
        "Movements aren't available right now.",
      ),
    ).toBeInTheDocument();
  });

  it("says movements couldn't be loaded when the request fails", async () => {
    await show("network");
    expect(
      within(movementsTable()).getByText("Movements couldn't be loaded."),
    ).toBeInTheDocument();
  });
});

describe("live map: server Retry-After (adsb.lol short-term limit)", () => {
  it("doesn't poll aircraft again before the server's Retry-After, then retries", async () => {
    const limited = {
      ...fixture("error-503-busy"),
      headers: { "Retry-After": "120" },
    } as Route;
    const replies: Route[] = [limited, fixture("aircraft-egll-available")];
    layers.aircraft = () =>
      replies.shift() ?? fixture("aircraft-egll-available");
    const fetch = await renderMap();
    await setOnScreen(true);
    await settle();
    expect(calls(fetch, "/aircraft")).toBe(1);
    await settle(31_000); // the 30 s interval fires: held until Retry-After
    expect(calls(fetch, "/aircraft")).toBe(1);
    await settle(87_000); // about 118 s: three interval ticks held
    expect(calls(fetch, "/aircraft")).toBe(1);
    await settle(3_000); // past 120 s: the retry, then polling resumes
    expect(calls(fetch, "/aircraft")).toBeGreaterThanOrEqual(2);
  });
});

describe("live map: polling never cancels a request in flight", () => {
  it("a polling tick doesn't abort a slow recovery after Retry-After", async () => {
    const limited = {
      ...fixture("error-503-busy"),
      headers: { "Retry-After": "25" },
    } as Fixture;
    const fetch = await renderMap();
    let aircraftCalls = 0;
    let aborted = 0;
    const base = fetch.getMockImplementation()!;
    fetch.mockImplementation(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        if (!String(input).includes("/aircraft")) return base(input, init);
        aircraftCalls += 1;
        if (aircraftCalls === 1) return response(limited);
        if (aircraftCalls === 2) {
          // The recovery answers slowly, across the 30 s polling tick.
          await new Promise<void>((resolve, reject) => {
            const timer = setTimeout(resolve, 10_000);
            init?.signal?.addEventListener("abort", () => {
              aborted += 1;
              clearTimeout(timer);
              reject(new DOMException("aborted", "AbortError"));
            });
          });
        }
        return response(fixture("aircraft-egll-available"));
      },
    );
    await setOnScreen(true);
    await settle();
    expect(aircraftCalls).toBe(1);
    await settle(26_000); // the retry at 25 s starts, slowly
    expect(aircraftCalls).toBe(2);
    await settle(6_000); // the 30 s tick passes while it's in flight
    expect(aborted).toBe(0);
    expect(aircraftCalls).toBe(2);
    await settle(5_000); // the recovery answers
    expect(aborted).toBe(0);
  });
});
