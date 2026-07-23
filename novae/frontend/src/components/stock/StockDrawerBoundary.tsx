import { TriangleAlert, X } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";

interface StockDrawerBoundaryProps {
  children: ReactNode;
  resetKey: string | null;
  onClose: () => void;
}

interface StockDrawerBoundaryState {
  error: Error | null;
}

export class StockDrawerBoundary extends Component<
  StockDrawerBoundaryProps,
  StockDrawerBoundaryState
> {
  state: StockDrawerBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): StockDrawerBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("股票详情渲染失败", {
      stock: this.props.resetKey,
      error: error.message,
      componentStack: info.componentStack,
    });
  }

  componentDidUpdate(previous: StockDrawerBoundaryProps) {
    if (previous.resetKey !== this.props.resetKey && this.state.error) {
      this.setState({ error: null });
    }
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="stock-drawer-layer">
        <button
          className="drawer-backdrop"
          type="button"
          aria-label="关闭股票详情"
          onClick={this.props.onClose}
        />
        <aside
          className="stock-drawer"
          role="dialog"
          aria-modal="true"
          aria-labelledby="stock-drawer-error-title"
        >
          <header className="stock-drawer-header">
            <div>
              <span>股票详情</span>
              <h2 id="stock-drawer-error-title">详情暂时无法显示</h2>
            </div>
            <button
              className="icon-button"
              type="button"
              aria-label="关闭股票详情"
              title="关闭"
              onClick={this.props.onClose}
            >
              <X aria-hidden="true" size={18} />
            </button>
          </header>
          <div className="stock-drawer-body">
            <div className="drawer-error" role="alert">
              <TriangleAlert aria-hidden="true" size={18} />
              <span>详情数据格式异常，请关闭后重新打开；列表数据不受影响。</span>
            </div>
          </div>
        </aside>
      </div>
    );
  }
}
