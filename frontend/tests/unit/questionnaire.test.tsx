import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { ErrorBoundary } from "../../src/components/ErrorBoundary";
import { normalizeDefinition, shapeError } from "../../src/features/questionnaire/definition";
import { QuestionnairePage } from "../../src/features/questionnaire/QuestionnairePage";
// Exact copy of the backend's DEFAULT_DEFINITION; a backend test fails if the two differ.
import seeded from "../fixtures/seeded-questionnaire.json";

function mockApi(definition: unknown, status = "published") {
  const version = {
    id: 1, version: 1, title: "Student onboarding v1", status, definition, created_by: "seed",
    created_at: "2026-03-10T04:30:00Z", updated_at: "2026-03-10T04:30:00Z", published_at: null,
  };
  vi.stubGlobal("fetch", vi.fn(async (url: string) =>
    new Response(JSON.stringify(String(url).endsWith("/validate") ? { errors: [] } : [version]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
}

function renderPage() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><QuestionnairePage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("QuestionnairePage", () => {
  // Raw seed on purpose: the page must survive it even if the API does not fill in defaults.
  it.each(["published", "draft"])("renders every seeded question (%s)", async (status) => {
    mockApi(seeded, status);
    const { container } = renderPage();
    await screen.findByDisplayValue("Are you preparing for a competitive examination?");
    expect(container.querySelectorAll("fieldset")).toHaveLength(seeded.questions.length);
  });

  it.each([{}, { questions: null }, { start: "a", questions: [{ id: "a", branches: [{}], options: null }] }])(
    "renders an incomplete draft: %j", async (definition) => {
      mockApi(definition, "draft");
      renderPage();
      expect(await screen.findByText("Draft v1")).toBeInTheDocument();
    });

  it("keeps the editor alive while malformed JSON is typed, and blocks saving it", async () => {
    mockApi(seeded, "draft");
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "JSON" }));
    const box = screen.getByLabelText("Questionnaire JSON");
    for (const text of ["{}", "5", "null", '{"questions": null}', '{"questions": [null]}', "{"]) {
      fireEvent.change(box, { target: { value: text } });
      expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
      expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();
    }
    fireEvent.change(box, { target: { value: JSON.stringify(seeded) } });
    await waitFor(() => expect(screen.getByRole("button", { name: "Save draft" })).toBeEnabled());
  });
});

describe("normalizeDefinition", () => {
  it("fills optional fields and keeps existing rules", () => {
    const d = normalizeDefinition(seeded);
    expect(d).toMatchObject(seeded);
    d.questions.forEach((q) => {
      expect(Array.isArray(q.options) && Array.isArray(q.branches)).toBe(true);
    });
    expect(normalizeDefinition(d)).toEqual(d);
  });
  it("accepts the seed and reports wrongly typed fields", () => {
    expect(shapeError(seeded)).toBeNull();
    expect(shapeError({ questions: [{ id: "a", branches: "x" }] })).toMatch(/branches must be a list/);
  });
});

describe("ErrorBoundary", () => {
  it("contains a page crash and recovers on navigation", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const Broken = (): never => {
      throw new Error("boom");
    };
    const page = (key: string, child: React.ReactNode) => (
      <div><nav>Sidebar</nav><ErrorBoundary resetKey={key}>{child}</ErrorBoundary></div>
    );
    const { rerender } = render(page("/a", <Broken />));
    expect(screen.getByRole("alert")).toHaveTextContent("This page could not be displayed");
    expect(screen.getByText("Sidebar")).toBeInTheDocument();
    rerender(page("/b", <p>Healthy page</p>));
    expect(screen.getByText("Healthy page")).toBeInTheDocument();
  });
});
