import React from "react";

const ERROR_BOUNDARY_TEXT = {
  "zh-CN": {
    title: "界面渲染异常",
    description: "当前页面组件发生错误，应用没有继续白屏。你可以刷新窗口后继续操作。",
    reload: "刷新窗口",
  },
  "en-US": {
    title: "Interface Render Error",
    description: "A page component failed to render. The app avoided a blank screen. Refresh the window to continue.",
    reload: "Refresh Window",
  },
} as const;

function getErrorBoundaryText() {
  const savedLanguage = window.localStorage.getItem("tg-fusion.language");
  return savedLanguage === "en-US" ? ERROR_BOUNDARY_TEXT["en-US"] : ERROR_BOUNDARY_TEXT["zh-CN"];
}

type ErrorBoundaryProps = {
  children: React.ReactNode;
};

type ErrorBoundaryState = {
  error: Error | null;
};

export class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error("React render error:", error, info);
  }

  render() {
    if (!this.state.error) return this.props.children;
    const text = getErrorBoundaryText();

    return (
      <div className="app-error-boundary" role="alert">
        <div className="app-error-card">
          <h1>{text.title}</h1>
          <p>{text.description}</p>
          <pre>{this.state.error.message}</pre>
          <button type="button" onClick={() => window.location.reload()}>
            {text.reload}
          </button>
        </div>
      </div>
    );
  }
}
