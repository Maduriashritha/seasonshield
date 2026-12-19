import { Component, type ErrorInfo, type ReactNode } from 'react'

type Props = { children: ReactNode }
type State = { hasError: boolean; message: string }

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: '' }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message || 'An unexpected rendering error occurred.' }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('SeasonShield UI boundary caught error:', error, info.componentStack)
  }

  render() {
    if (!this.state.hasError) return this.props.children
    return (
      <div
        role="alert"
        className="m-6 rounded-2xl border border-line bg-panel p-6 text-ink shadow-panel"
      >
        <h2 className="font-heading text-xl font-extrabold">Something went wrong</h2>
        <p className="mt-2 text-sm text-muted">{this.state.message}</p>
        <button
          type="button"
          className="mt-4 inline-flex min-h-11 items-center rounded-lg bg-forest px-4 text-sm font-semibold text-white"
          onClick={() => this.setState({ hasError: false, message: '' })}
        >
          Retry view
        </button>
      </div>
    )
  }
}
