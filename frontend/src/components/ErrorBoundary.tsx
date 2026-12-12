import { Component, type ReactNode } from 'react';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: '' };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex h-screen w-screen flex-col items-center justify-center bg-[#0a0e14] p-6 text-center text-white">
          <h2 className="text-lg font-semibold text-[#ff3b5c]">
            Mission Control Render Error
          </h2>
          <p className="mono mt-2 text-xs text-slate-400">{this.state.message}</p>
          <button
            onClick={() => window.location.reload()}
            className="mt-4 rounded-lg bg-cyan-400 px-4 py-2 text-xs font-semibold text-[#0a0e14]"
          >
            Reload Application
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
