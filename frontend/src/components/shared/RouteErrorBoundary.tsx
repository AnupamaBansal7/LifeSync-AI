import React from 'react';
import { Card, Button } from '../ui/Primitives';
import { AlertTriangle, RotateCcw } from 'lucide-react';

interface State {
  hasError: boolean;
  error: Error | null;
}

export class RouteErrorBoundary extends React.Component<{ children: React.ReactNode }, State> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error) {
    console.error('Route rendering error:', error);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="p-6 max-w-xl mx-auto mt-10">
          <Card className="border-rose-500/40 space-y-4 text-center">
            <AlertTriangle className="w-8 h-8 text-rose-400 mx-auto" />
            <h2 className="text-base font-semibold text-[var(--fg)]">This workspace encountered an error</h2>
            <p className="text-xs text-[var(--fg-muted)]">{this.state.error?.message || 'Unexpected rendering error.'}</p>
            <div className="flex justify-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  this.setState({ hasError: false, error: null });
                  window.location.href = '/today';
                }}
              >
                <RotateCcw className="w-3.5 h-3.5" /> Return to Today
              </Button>
            </div>
          </Card>
        </div>
      );
    }
    return this.props.children;
  }
}
