import { Component, type ErrorInfo, type ReactNode } from 'react'

/**
 * Keeps one broken page from blanking the whole app. The usual real-world cause is a redeploy: a tab opened before it asks
 * for page files that no longer exist. Reloading fetches the new version. Header and navigation stay usable around it.
 */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state = { error: null as Error | null }

  static getDerivedStateFromError(error: Error) { return { error } }

  componentDidCatch(error: Error, info: ErrorInfo) { console.error('Page failed to render', error, info.componentStack) }

  componentDidUpdate(prev: { resetKey?: string }) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null })   // moving to another page tries again
  }

  render() {
    if (!this.state.error) return this.props.children
    const stale = /dynamically imported module|Importing a module script failed|Loading chunk|Failed to fetch/i.test(this.state.error.message)
    return (
      <div role="alert" className="mx-auto grid max-w-md gap-3 p-8 text-center">
        <p className="text-lg font-semibold">{stale ? 'A new version is available' : 'This page could not be shown'}</p>
        <p className="text-sm text-muted">{stale ? 'The site was updated while this tab was open. Reload to get the latest version.' : 'Something went wrong while drawing this page. Reloading usually fixes it.'}</p>
        <button className="mx-auto rounded-md bg-accent px-4 py-2 text-canvas" onClick={() => location.reload()}>Reload</button>
      </div>
    )
  }
}
