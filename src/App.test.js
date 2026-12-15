import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import ResearchWorkspace from "./components/ResearchWorkspace";
import { askWorkspacePaper as askPaperQuestion, workspaceRequest } from "./services/workspace";

test("stops waiting and displays a failed search job", async () => {
  let started = false;
  workspaceRequest.mockImplementation(async (action) => {
    if (action === 'search') { started = true; return { revision: '7' }; }
    return started ? { revision: '7', status: 'failed', error: 'Clustering worker failed' } : { papers: [paper] };
  });
  render(<ResearchWorkspace />);
  await screen.findByRole("button", { name: paper.title });
  fireEvent.change(screen.getByLabelText("Search arXiv"), {
    target: { value: "robot" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Search papers" }));
  expect(
    await screen.findByRole("alert", {}, { timeout: 4000 }),
  ).toHaveTextContent("Clustering worker failed");
  expect(
    screen.getByRole("button", { name: "Search papers" }),
  ).not.toBeDisabled();
});

jest.mock("react-chartjs-2", () => ({
  Scatter: () => <div data-testid="timeline-chart" />,
}));
jest.mock("./services/workspace", () => ({
  askWorkspacePaper: jest.fn(),
  workspaceRequest: jest.fn(),
  prepareWorkspacePaper: jest.fn(),
}));

const paper = {
  id: "2605.12345",
  title: "Grounded Robot Learning",
  authors: "A Researcher",
  abstract: "A method for robot navigation.",
  published: "2026-05-01",
  topic_label: "Robot learning",
  topic_keywords: "navigation;robotics",
  url: "https://arxiv.org/abs/2605.12345",
};

test("adds, deduplicates and removes keyword chips", async () => {
  render(<ResearchWorkspace />);
  await screen.findByRole("button", { name: paper.title });
  const input = screen.getByLabelText("Search arXiv");
  fireEvent.change(input, { target: { value: "LLM" } });
  fireEvent.keyDown(input, { key: "Enter" });
  fireEvent.change(input, { target: { value: "reinforcement learning" } });
  fireEvent.click(screen.getByRole("button", { name: "Add keyword" }));
  fireEvent.change(input, { target: { value: "llm," } });
  expect(screen.getByText("2 / 20 keywords")).toBeInTheDocument();
  expect(
    screen.getByRole("button", {
      name: "Remove keyword reinforcement learning",
    }),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Remove keyword llm" }));
  expect(screen.getByText("1 / 20 keywords")).toBeInTheDocument();
});

test("submits multiple phrases and the selected match mode", async () => {
  render(<ResearchWorkspace />);
  await screen.findByRole("button", { name: paper.title });
  fireEvent.change(screen.getByLabelText("Search arXiv"), {
    target: { value: "LLM, reinforcement learning" },
  });
  fireEvent.change(screen.getByLabelText("Keyword matching"), {
    target: { value: "any" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Search papers" }));
  await waitFor(() =>
    expect(
      workspaceRequest.mock.calls.some(([action]) => action === "search"),
    ).toBe(true),
  );
  const [, options] = workspaceRequest.mock.calls.find(
    ([action]) => action === "search",
  );
  expect(options).toMatchObject({
    search_terms: ["LLM", "reinforcement learning"],
    match_mode: "any",
  });
});

beforeEach(() => {
  localStorage.clear();
  jest.clearAllMocks();
  workspaceRequest.mockImplementation(async (action) => action === 'search' ? { revision: '7' } : { papers: [paper], revision: '7', status: 'completed' });
});

test("loads papers, filters the collection, and clears filters", async () => {
  render(<ResearchWorkspace />);
  await screen.findByRole("button", { name: paper.title });
  fireEvent.change(screen.getByLabelText("Filter current papers"), {
    target: { value: "missing paper" },
  });
  expect(screen.getByText("No matching papers")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(screen.getByRole("button", { name: paper.title })).toBeInTheDocument();
});

test("keeps bookmarks in memory and switches research views", async () => {
  render(<ResearchWorkspace />);
  await screen.findByRole("button", { name: paper.title });
  fireEvent.click(screen.getByRole("button", { name: `Save ${paper.title}` }));
  expect(localStorage.getItem("lite-saved-papers")).toBeNull();
  expect(screen.getByRole('button', { name: `Unsave ${paper.title}` })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "Topics" }));
  expect(
    screen.getByRole("heading", { name: "Robot learning" }),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "Timeline" }));
  expect(screen.getByTestId("timeline-chart")).toBeInTheDocument();
});

test("asks the selected paper with LoRA and displays page evidence", async () => {
  askPaperQuestion.mockResolvedValue({
    answer: "Robot learning [1].",
    model_source: "mlx_lora",
    document_status: "ready",
    citations: [
      {
        id: 1,
        page: 4,
        passage: "Page four evidence.",
        url: `${paper.url}#page=4`,
      },
    ],
  });
  render(<ResearchWorkspace />);
  await screen.findByRole("button", { name: paper.title });
  fireEvent.click(screen.getByRole("button", { name: "Ask paper" }));
  fireEvent.change(screen.getByLabelText("Paper answer model"), { target: { value: "mlx_lora" } });
  fireEvent.change(screen.getByLabelText("Question about selected paper"), {
    target: { value: "Explain the method" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send question" }));
  await screen.findByText("Robot learning [1].");
  expect(askPaperQuestion).toHaveBeenCalledWith(
    paper.id,
    "Explain the method",
    "mlx_lora",
  );
  expect(screen.getByText("Page 4")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Open source/ })).toHaveAttribute(
    "href",
    `${paper.url}#page=4`,
  );
  fireEvent.click(screen.getByRole("button", { name: "Close paper reader" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("reports an unavailable backend instead of inventing papers", async () => {
  workspaceRequest.mockRejectedValue(new Error("Backend unavailable"));
  render(<ResearchWorkspace />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Backend unavailable",
  );
  expect(
    screen.queryByRole("button", { name: paper.title }),
  ).not.toBeInTheDocument();
});

test("keeps the question when the selected model is unavailable", async () => {
  askPaperQuestion.mockRejectedValue(new Error("mlx_lora unavailable"));
  render(<ResearchWorkspace />);
  await screen.findByRole("button", { name: paper.title });
  fireEvent.click(screen.getByRole("button", { name: "Ask paper" }));
  fireEvent.change(screen.getByLabelText("Paper answer model"), { target: { value: "mlx_lora" } });
  fireEvent.change(screen.getByLabelText("Question about selected paper"), {
    target: { value: "What is the contribution?" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send question" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "mlx_lora unavailable",
  );
  expect(screen.getByLabelText("Question about selected paper")).toHaveValue(
    "What is the contribution?",
  );
});

test("chat refinement changes the visible papers and can be cleared", async () => {
  workspaceRequest.mockImplementation(async (action) => action === 'refine'
    ? { paper_ids: [], answer: 'No matching papers in the current collection.' }
    : { papers: [paper], revision: '7', status: 'completed' });
  render(<ResearchWorkspace />);
  await screen.findByRole('button', { name: paper.title });
  fireEvent.click(screen.getByRole('tab', { name: 'Ask research' }));
  fireEvent.change(screen.getByLabelText('Research question'), { target: { value: 'cancer papers' } });
  fireEvent.click(screen.getByRole('button', { name: 'Filter papers' }));
  await screen.findByRole('button', { name: 'Clear topic refinement' });
  expect(screen.queryByRole('button', { name: paper.title })).not.toBeInTheDocument();
  expect(workspaceRequest).toHaveBeenCalledWith('refine', expect.objectContaining({ question: 'cancer papers', paper_ids: [paper.id] }));
  fireEvent.click(screen.getByRole('button', { name: 'Clear topic refinement' }));
  expect(screen.getByRole('button', { name: paper.title })).toBeInTheDocument();
});
