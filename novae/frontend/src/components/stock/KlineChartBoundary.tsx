import { TriangleAlert } from "lucide-react";
import {
  Component,
  type ErrorInfo,
  type ReactNode,
} from "react";

const CHUNK_RETRY_KEY = "novae:kline-chunk-retry";

export function isLazyChunkError(error: Error): boolean {
  return /ChunkLoadError|Loading chunk .* failed|Failed to fetch dynamically imported module/i
    .test(`${error.name} ${error.message}`);
}

interface KlineChartBoundaryProps {
  children: ReactNode;
  resetKey: string;
  reload?: () => void;
  storage?: Pick<Storage, "getItem" | "setItem"> | null;
}

interface KlineChartBoundaryState {
  error: Error | null;
}

function browserStorage(): Pick<Storage, "getItem" | "setItem"> | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export class KlineChartBoundary extends Component<
  KlineChartBoundaryProps,
  KlineChartBoundaryState
> {
  state: KlineChartBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): KlineChartBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("K 线图表加载失败", {
      code: this.props.resetKey,
      error: error.message,
      componentStack: info.componentStack,
    });
    if (!isLazyChunkError(error)) return;

    const storage = this.props.storage === undefined
      ? browserStorage()
      : this.props.storage;
    try {
      if (storage?.getItem(CHUNK_RETRY_KEY) === "1") return;
      storage?.setItem(CHUNK_RETRY_KEY, "1");
      this.reload();
    } catch {
      // Storage may be disabled; the visible manual recovery remains available.
    }
  }

  componentDidUpdate(previous: KlineChartBoundaryProps) {
    if (previous.resetKey !== this.props.resetKey && this.state.error) {
      this.setState({ error: null });
    }
  }

  private reload = () => {
    if (this.props.reload) {
      this.props.reload();
      return;
    }
    window.location.reload();
  };

  render() {
    if (!this.state.error) return this.props.children;

    return (
      <div className="drawer-chart-error" role="alert">
        <TriangleAlert aria-hidden="true" size={18} />
        <div>
          <strong>图表暂时无法显示</strong>
          <p>股票详情的其他内容仍可继续查看。</p>
        </div>
        <button type="button" onClick={this.reload}>刷新页面</button>
      </div>
    );
  }
}
