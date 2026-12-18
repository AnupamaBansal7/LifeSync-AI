import React from 'react';
import { Link } from 'react-router-dom';
import { Compass } from 'lucide-react';
import { Card } from '../ui/Primitives';

export const NotFoundPage: React.FC = () => (
  <div className="p-8 max-w-lg mx-auto mt-12">
    <Card className="text-center space-y-4 py-10">
      <Compass className="w-10 h-10 text-[var(--primary)] mx-auto" />
      <div className="space-y-1">
        <h2 className="text-lg font-semibold text-[var(--fg)]">Page Not Found</h2>
        <p className="text-xs text-[var(--fg-muted)]">
          The workspace route you requested does not exist in LifeSync AI.
        </p>
      </div>
      <Link
        to="/today"
        className="inline-flex items-center px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-medium transition"
      >
        Go to Today
      </Link>
    </Card>
  </div>
);
