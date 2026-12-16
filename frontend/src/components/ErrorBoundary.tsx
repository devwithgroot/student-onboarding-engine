import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button } from "./ui";

interface Props {
  children: ReactNode;
  /** When this changes (e.g. the route), the error is cleared and children render again. */
  resetKey?: string;
}

/** Contains a render failure. Without one, React unmounts the whole app and leaves a blank page. */
export class ErrorBoundary extends Component<Props, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Page failed to render", error, info.componentStack);
  }

  componentDidUpdate(prev: Props) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" className="m-6 max-w-xl rounded-lg border border-rose-200 bg-rose-50 p-5 text-sm text-rose-800">
        <h1 className="text-base font-semibold">This page could not be displayed</h1>
        <p className="my-2">Something went wrong while showing this page. You can try again or go to another page.</p>
        <Button size="sm" onClick={() => this.setState({ error: null })}>Try again</Button>
      </div>
    );
  }
}
