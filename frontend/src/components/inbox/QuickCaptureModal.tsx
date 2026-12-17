import React, { useState } from 'react';
import { Inbox, Plus, X } from 'lucide-react';
import { Button } from '../ui/Primitives';

interface QuickCaptureModalProps {
  isOpen: boolean;
  onClose: () => void;
  onCapture: (rawContent: string) => Promise<void>;
  onOpenInbox: () => void;
}

export const QuickCaptureModal: React.FC<QuickCaptureModalProps> = ({
  isOpen,
  onClose,
  onCapture,
  onOpenInbox,
}) => {
  const [content, setContent] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!isOpen) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!content.trim()) return;
    setSaving(true);
    setError(null);
    try {
      await onCapture(content.trim());
      setContent('');
      onClose();
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Capture failed');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label="Global Quick Capture"
    >
      <div className="w-full max-w-lg rounded-2xl bg-[var(--surface)] border border-[var(--border)] p-5 shadow-2xl space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold text-[var(--fg)]">
            <Inbox className="w-4 h-4 text-indigo-400" />
            <span>Quick Capture to Universal Inbox</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Quick Capture"
            className="p-1.5 rounded-lg text-[var(--fg-muted)] hover:text-[var(--fg)] cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3">
          <textarea
            autoFocus
            rows={3}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Capture any task, idea, commitment, URL, reminder, or goal..."
            className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] p-3 text-sm text-[var(--fg)] placeholder:text-[var(--fg-muted)] focus:outline-none focus:ring-2 focus:ring-indigo-500/50"
          />
          {error && <p className="text-xs text-rose-400">{error}</p>}
          <div className="flex items-center justify-between">
            <button
              type="button"
              onClick={() => {
                onClose();
                onOpenInbox();
              }}
              className="text-xs text-indigo-400 hover:underline cursor-pointer"
            >
              Open Full Inbox
            </button>
            <div className="flex gap-2">
              <Button type="button" variant="ghost" size="sm" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" size="sm" loading={saving}>
                <Plus className="w-3.5 h-3.5 mr-1" /> Save to Inbox
              </Button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
};
