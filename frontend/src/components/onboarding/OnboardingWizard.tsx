import React, { useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Clock,
  Compass,
  Globe,
  Sparkles,
  Target,
} from 'lucide-react';
import type { Role, User } from '../../types';
import { Button, Card } from '../ui/Primitives';

interface OnboardingWizardProps {
  user: User;
  rolesCatalog: Role[];
  onComplete: (data: any) => Promise<void>;
  loading: boolean;
}

const LIFE_AREA_OPTIONS = [
  { slug: 'personal', label: 'Personal Growth & Wellness', desc: 'Daily habits, health, reading, life admin' },
  { slug: 'professional', label: 'Professional Career', desc: 'Deep work sprints, deliverables, meetings' },
  { slug: 'student', label: 'Academic & Learning', desc: 'Courses, exams, assignments, research' },
  { slug: 'entrepreneur', label: 'Builder / Founder', desc: 'Product roadmap, milestones, growth goals' },
];

export const OnboardingWizard: React.FC<OnboardingWizardProps> = ({
  user,
  onComplete,
  loading,
}) => {
  const [step, setStep] = useState(1);
  const [selectedRoles, setSelectedRoles] = useState<string[]>(['personal']);
  const [primaryRole, setPrimaryRole] = useState<string>('personal');

  const [timezone, setTimezone] = useState<string>(
    user.preferences?.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  );
  const [workHoursStart, setWorkHoursStart] = useState<string>('09:00');
  const [workHoursEnd, setWorkHoursEnd] = useState<string>('17:00');

  const [initialGoal, setInitialGoal] = useState<string>('');
  const [firstCommitment, setFirstCommitment] = useState<string>('');

  const toggleRole = (slug: string) => {
    if (selectedRoles.includes(slug)) {
      if (selectedRoles.length === 1) return;
      const next = selectedRoles.filter((s) => s !== slug);
      setSelectedRoles(next);
      if (primaryRole === slug) setPrimaryRole(next[0]);
    } else {
      setSelectedRoles([...selectedRoles, slug]);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const goalsList = [initialGoal.trim(), firstCommitment.trim()].filter(Boolean);
    const payload = {
      roles: selectedRoles.map((slug) => ({
        role_slug: slug,
        is_primary: slug === primaryRole,
        context_metadata: {},
      })),
      headline: `${primaryRole.charAt(0).toUpperCase() + primaryRole.slice(1)} Workspace`,
      organization: '',
      focus_areas: [],
      work_hours_start: workHoursStart,
      work_hours_end: workHoursEnd,
      morning_routine: '',
      timezone,
      training_data_opt_in: false,
      enabled_modules: ['tasks', 'calendar', 'goals', 'habits', 'memory', 'automations', 'analytics'],
      initial_goals: goalsList,
    };
    await onComplete(payload);
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-4 sm:p-8 bg-[var(--bg)] text-[var(--fg)]">
      <Card className="w-full max-w-2xl p-6 sm:p-8 space-y-6 shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[var(--border)] pb-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-xl bg-indigo-500/15 text-indigo-400 border border-indigo-500/30">
              <Compass className="w-5 h-5" />
            </div>
            <div>
              <div className="text-[11px] font-mono uppercase tracking-wider text-indigo-400">
                Step {step} of 4
              </div>
              <h2 className="text-lg font-bold text-[var(--fg)]">
                {step === 1 && 'Select Your Life Areas'}
                {step === 2 && 'Timezone & Working Hours'}
                {step === 3 && 'First Goal or Commitment'}
                {step === 4 && 'Launch & Generate First Plan'}
              </h2>
            </div>
          </div>
          <div className="flex gap-1.5">
            {[1, 2, 3, 4].map((s) => (
              <div
                key={s}
                className={`w-8 h-1.5 rounded-full transition-all ${
                  s === step ? 'bg-indigo-500' : s < step ? 'bg-indigo-800' : 'bg-[var(--surface-elevated)]'
                }`}
              />
            ))}
          </div>
        </div>

        <form
          onSubmit={
            step === 4
              ? handleSubmit
              : (e) => {
                  e.preventDefault();
                  setStep((s) => s + 1);
                }
          }
          className="space-y-6"
        >
          {step === 1 && (
            <div className="space-y-4">
              <p className="text-xs text-[var(--fg-muted)]">
                Choose the life areas LifeSync should organize for {user.full_name || user.email}. Additional preferences can be tuned progressively in Settings.
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {LIFE_AREA_OPTIONS.map((opt) => {
                  const active = selectedRoles.includes(opt.slug);
                  return (
                    <button
                      key={opt.slug}
                      type="button"
                      onClick={() => toggleRole(opt.slug)}
                      className={`p-4 rounded-xl border text-left transition cursor-pointer ${
                        active
                          ? 'bg-indigo-500/15 border-indigo-500 text-[var(--fg)]'
                          : 'bg-[var(--surface-elevated)] border-[var(--border)] text-[var(--fg-muted)]'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-sm font-semibold">{opt.label}</span>
                        {active && <Check className="w-4 h-4 text-indigo-400" />}
                      </div>
                      <div className="text-[11px] text-[var(--fg-muted)] mt-1">{opt.desc}</div>
                    </button>
                  );
                })}
              </div>

              <label className="block text-xs space-y-1.5">
                <span className="text-[var(--fg-muted)] font-medium">Primary Focus Area</span>
                <select
                  value={primaryRole}
                  onChange={(e) => setPrimaryRole(e.target.value)}
                  className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2 text-xs text-[var(--fg)] capitalize"
                >
                  {selectedRoles.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}

          {step === 2 && (
            <div className="space-y-4 text-xs">
              <p className="text-[var(--fg-muted)]">
                Adaptive Planner &amp; Capacity Intelligence compute available focus blocks strictly inside these hours.
              </p>
              <label className="block space-y-1.5">
                <span className="font-medium text-[var(--fg)] flex items-center gap-1.5">
                  <Globe className="w-3.5 h-3.5 text-indigo-400" /> Local Timezone
                </span>
                <input
                  type="text"
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                  className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2.5 text-[var(--fg)]"
                />
              </label>

              <div className="grid grid-cols-2 gap-4">
                <label className="block space-y-1.5">
                  <span className="font-medium text-[var(--fg)] flex items-center gap-1.5">
                    <Clock className="w-3.5 h-3.5 text-indigo-400" /> Workday Start
                  </span>
                  <input
                    type="time"
                    value={workHoursStart}
                    onChange={(e) => setWorkHoursStart(e.target.value)}
                    className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2.5 text-[var(--fg)]"
                  />
                </label>

                <label className="block space-y-1.5">
                  <span className="font-medium text-[var(--fg)] flex items-center gap-1.5">
                    <Clock className="w-3.5 h-3.5 text-indigo-400" /> Workday End
                  </span>
                  <input
                    type="time"
                    value={workHoursEnd}
                    onChange={(e) => setWorkHoursEnd(e.target.value)}
                    className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2.5 text-[var(--fg)]"
                  />
                </label>
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="space-y-4 text-xs">
              <p className="text-[var(--fg-muted)]">
                Add one concrete goal or upcoming commitment so LifeSync can immediately rank priorities and draft your initial plan.
              </p>
              <label className="block space-y-1.5">
                <span className="font-medium text-[var(--fg)] flex items-center gap-1.5">
                  <Target className="w-3.5 h-3.5 text-emerald-400" /> Initial Goal (Optional)
                </span>
                <input
                  type="text"
                  value={initialGoal}
                  onChange={(e) => setInitialGoal(e.target.value)}
                  placeholder="e.g. Complete FastAPI architecture module within 30 days"
                  className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2.5 text-[var(--fg)]"
                />
              </label>

              <label className="block space-y-1.5">
                <span className="font-medium text-[var(--fg)]">Top Priority Task This Week (Optional)</span>
                <input
                  type="text"
                  value={firstCommitment}
                  onChange={(e) => setFirstCommitment(e.target.value)}
                  placeholder="e.g. Prepare project status briefing"
                  className="w-full rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-2.5 text-[var(--fg)]"
                />
              </label>
            </div>
          )}

          {step === 4 && (
            <div className="space-y-4">
              <div className="p-4 rounded-xl bg-[var(--surface-elevated)] border border-[var(--border)] space-y-2 text-xs">
                <div className="flex items-center gap-2 font-semibold text-emerald-400">
                  <CheckCircle2 className="w-4 h-4" /> Ready to initialize your workspace
                </div>
                <div className="text-[var(--fg-muted)]">
                  <strong>Life Areas:</strong> {selectedRoles.join(', ')} (primary: {primaryRole})
                </div>
                <div className="text-[var(--fg-muted)]">
                  <strong>Workday:</strong> {workHoursStart} – {workHoursEnd} ({timezone})
                </div>
                {initialGoal.trim() && (
                  <div className="text-[var(--fg-muted)]">
                    <strong>Starting Goal:</strong> {initialGoal.trim()}
                  </div>
                )}
              </div>
              <p className="text-xs text-[var(--fg-muted)]">
                Launching will save your preferences, generate your first Today plan, and open your Today workspace.
              </p>
            </div>
          )}

          {/* Controls */}
          <div className="flex items-center justify-between pt-4 border-t border-[var(--border)]">
            {step > 1 ? (
              <Button type="button" variant="ghost" size="sm" onClick={() => setStep((s) => s - 1)}>
                <ArrowLeft className="w-4 h-4 mr-1" /> Back
              </Button>
            ) : (
              <span />
            )}

            <Button type="submit" size="sm" loading={loading}>
              {step === 4 ? (
                <>
                  <Sparkles className="w-4 h-4 mr-1.5" /> Launch LifeSync &amp; Build Plan
                </>
              ) : (
                <>
                  Continue <ArrowRight className="w-4 h-4 ml-1" />
                </>
              )}
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
};
