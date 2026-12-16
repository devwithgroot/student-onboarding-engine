import { formatRoutes, parseRoutes } from "../../src/features/settings/routes";
import { fmtDateTime, fmtHours, splitLinks } from "../../src/utils/format";
import { validatePhone } from "../../src/utils/validation";

describe("channel route parsing", () => {
  it("parses parallel routes and fallbacks", () => {
    expect(parseRoutes("whatsapp > sms, email")).toEqual({ routes: [["whatsapp", "sms"], ["email"]], error: null });
  });
  it("rejects unknown and duplicate channels", () => {
    expect(parseRoutes("pigeon").error).toMatch(/Unknown channel/);
    expect(parseRoutes("sms, sms").error).toMatch(/only appear once/);
    expect(parseRoutes(" ").error).toMatch(/required/);
  });
  it("round-trips", () => {
    expect(formatRoutes(parseRoutes("whatsapp>sms,email").routes)).toBe("whatsapp > sms, email");
  });
});

describe("formatting", () => {
  it("always shows business time in IST regardless of browser timezone", () => {
    expect(fmtDateTime("2026-03-10T16:30:00Z")).toMatch(/10 Mar.*10:00.*pm IST/i);
  });
  it("formats durations", () => {
    expect(fmtHours(0.5)).toBe("30m");
    expect(fmtHours(5)).toBe("5h");
    expect(fmtHours(50)).toBe("2d 2h");
  });
  it("finds links in message bodies", () => {
    const parts = splitLinks("Open http://x.test/onboard/abc now");
    expect(parts.map((p) => p.href).filter(Boolean)).toEqual(["http://x.test/onboard/abc"]);
  });
});

describe("phone validation", () => {
  it("accepts E.164 and rejects local formats", () => {
    expect(validatePhone("+91 98765 43210", true)).toBeNull();
    expect(validatePhone("9876543210", true)).toMatch(/international/);
    expect(validatePhone("", false)).toBeNull();
    expect(validatePhone("", true)).toBe("Required");
  });
});
