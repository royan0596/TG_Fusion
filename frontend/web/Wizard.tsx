import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  ArrowLeftRegular, ArrowRightRegular, CheckmarkRegular, ChevronDownRegular,
  DismissRegular, SaveRegular,
} from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";
import { type Asset, type Draft, type Kind, isContinuous, uniqueTargets } from "./model";
import "./wizard.css";

type Props = {
  initial: Draft;
  assets: Asset[];
  onClose: () => void;
  onSave: (draft: Draft) => void;
  busy: boolean;
  error: string;
  guard: { current: (() => boolean) | null };
};

const targetLabel: Record<Kind, string> = {
  monitor: "groups", group: "groups", assistant: "groups",
  direct: "people", invite: "guests", join: "links",
};

// datetime-local uses the device's wall clock, while saved drafts use UTC.
function localMinute(date: Date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function formValues(draft: Draft) {
  return {
    name: draft.name,
    targets: draft.targets.join("\n"),
    destination: draft.destination,
    content: draft.content,
    consent: draft.confirmed,
    later: !!draft.startAt,
    date: draft.startAt ? localMinute(new Date(draft.startAt)) : "",
    duration: String(draft.hours || 24),
    budget: String(draft.budget || 20),
  };
}

type Fields = ReturnType<typeof formValues>;
type Issue = { field: keyof Fields; message: string };

function AssetPicker({ label, items, onPick }: {
  label: string; items: Asset[]; onPick: (text: string) => void;
}) {
  if (!items.length) return null;
  return (
    <label className="wizard-picker">
      {label}<ChevronDownRegular aria-hidden />
      <select aria-label={label} value="" onChange={event => {
        const item = items.find(asset => asset.id === event.target.value);
        if (item) onPick(item.content);
      }}>
        <option disabled value="">{label}</option>
        {items.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
    </label>
  );
}

export function Wizard({ initial, assets, onClose, onSave, busy, error, guard }: Props) {
  const { language, t } = useI18n();
  const w = (key: string, vars?: Record<string, string | number>) => t("wizard." + key, vars);
  const [step, setStep] = useState(2);
  const [original] = useState(() => formValues(initial));
  const [values, setValues] = useState(original);
  const [issue, setIssue] = useState<Issue | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { kind } = initial;
  const continuous = isContinuous(kind);
  const people = kind === "invite" || kind === "direct";
  const targets = uniqueTargets(values.targets);
  const count = targets.length;
  const duplicates = values.targets.split(/\r?\n/).filter(line => line.trim()).length - count;
  const hours = Number(values.duration);
  const budget = Number(values.budget);
  const scheduled = new Date(values.date);
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const contentLabel = kind === "invite" ? "" : w("content." + kind);
  const usage = continuous
    ? w("service", { n: count, hours, total: count * hours })
    : w("units." + kind, { n: count });

  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, [step]);

  useEffect(() => {
    if (issue) document.getElementById("wizard-" + issue.field)?.focus();
  }, [issue]);

  function update(changes: Partial<Fields>) {
    setIssue(null);
    const changedTargets = changes.targets !== undefined || changes.destination !== undefined;
    setValues({ ...values, ...changes, consent: changedTargets ? false : changes.consent ?? values.consent });
  }

  const dirty = JSON.stringify(values) !== JSON.stringify(original);
  useEffect(() => {
    // Android back / iOS swipe mirrors the Previous button before offering to discard.
    guard.current = () => {
      if (step === 2) return dirty && !window.confirm(t("wizard.discard"));
      setIssue(null);
      setStep(step - 1);
      return true;
    };
    return () => { guard.current = null; };
  }, [guard, step, dirty, t]);

  function close() {
    if (!dirty || window.confirm(w("discard"))) onClose();
  }

  function control(field: keyof Fields) {
    return {
      id: "wizard-" + field,
      "aria-invalid": issue?.field === field,
      "aria-describedby": issue?.field === field ? "wizard-error" : undefined,
    };
  }

  function invalid(field: keyof Fields, key: string = field) {
    setIssue({ field, message: w("invalid." + key, { label: contentLabel }) });
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const name = values.name.trim();
    const content = values.content.trim();
    const destination = values.destination.trim();
    if (step === 2) {
      if (!name || name.length > 80) return invalid("name");
      if (kind === "invite" && (!destination || destination.length > 200)) return invalid("destination");
      if (!count || count > 200 || targets.some(line => line.length > 200)) return invalid("targets");
      if (kind !== "join" && kind !== "invite" && !content) return invalid("content");
      if (content.length > 8000) return invalid("content", "longContent");
      if (!values.consent) return invalid("consent");
      setStep(3);
      return;
    }
    // Check again on save: a valid start can pass while the review is open.
    if (values.later && (!Number.isFinite(scheduled.getTime()) ||
      scheduled.getTime() <= Date.now() || localMinute(scheduled) !== values.date)) {
      setStep(3);
      return invalid("date");
    }
    if (continuous && (!Number.isInteger(hours) || hours < 1 || hours > 720)) return invalid("duration");
    if (kind === "assistant" && (!Number.isInteger(budget) || budget < 1 || budget > 1000)) return invalid("budget");
    if (step === 3) {
      setStep(4);
      return;
    }
    onSave({
      ...initial, name, targets, hours, budget, confirmed: values.consent,
      content: kind === "invite" ? "" : content,
      destination: kind === "invite" ? destination : "",
      startAt: values.later ? scheduled.toISOString() : "",
    });
  }

  const problem = issue?.message || (step === 4 ? error : "");
  return (
    <form className="wizard" onSubmit={submit} noValidate aria-busy={busy}>
      <header className="wizard-top">
        <div className="wizard-width">
          <h1 ref={heading} tabIndex={-1}>
            {w(initial.name ? "edit" : "create")} · {t("web.kind." + kind)}
          </h1>
          <button type="button" className="icon-button" aria-label={w("close")} disabled={busy} onClick={close}>
            <DismissRegular aria-hidden />
          </button>
        </div>
      </header>

      <div className="wizard-body wizard-width">
        <ol className="wizard-steps">
          {["kind", "content", "time", "review"].map((item, i) => (
            <li key={item} aria-current={step === i + 1 ? "step" : undefined} className={i + 1 < step ? "wizard-done" : undefined}>
              <span>{i + 1 < step ? <CheckmarkRegular aria-hidden /> : i + 1}</span>
              {w("steps." + item)}
            </li>
          ))}
        </ol>
        {step === 2 && (
          <section className="surface wizard-panel">
            <div className="wizard-field">
              <label htmlFor="wizard-name">{w("name")}</label>
              <input {...control("name")} className="field" required maxLength={80} placeholder={w("nameHint")}
                value={values.name} onChange={e => update({ name: e.target.value })} />
            </div>
            {kind === "invite" && (
              <div className="wizard-field">
                <label htmlFor="wizard-destination">{w("destination")}</label>
                <input {...control("destination")} className="field" required maxLength={200} placeholder={w("destinationHint")}
                  value={values.destination} onChange={e => update({ destination: e.target.value })} />
              </div>
            )}
            <div className="wizard-field">
              <div className="wizard-field-top">
                <label htmlFor="wizard-targets">{w(targetLabel[kind])}</label>
                <AssetPicker label={w("addList")} items={assets.filter(asset => asset.kind === (people ? "people" : "groups"))}
                  onPick={text => update({ targets: [values.targets, text].filter(Boolean).join("\n") })} />
              </div>
              <textarea {...control("targets")} className="field" rows={3} required placeholder={w("lines")} spellCheck={false}
                value={values.targets} onChange={e => update({ targets: e.target.value })} />
              <small className="muted" role="status">
                {w("count", { n: count })}{duplicates > 0 && " · " + w("repeats", { n: duplicates })}
              </small>
            </div>
            {kind !== "invite" && (
              <div className="wizard-field">
                <div className="wizard-field-top">
                  <label htmlFor="wizard-content">{contentLabel}</label>
                  {kind !== "join" && <AssetPicker label={w("addTemplate")} items={assets.filter(asset => asset.kind === "template")}
                    onPick={text => update({ content: [values.content, text].filter(Boolean).join("\n") })} />}
                </div>
                <textarea {...control("content")} className="field" rows={kind === "join" ? 2 : 4} required={kind !== "join"}
                  placeholder={w("example." + kind)} value={values.content} onChange={e => update({ content: e.target.value })} />
              </div>
            )}
            <label className="wizard-consent">
              <input {...control("consent")} type="checkbox" required checked={values.consent}
                onChange={e => update({ consent: e.target.checked })} />
              {w("consent." + kind)}
            </label>
          </section>
        )}

        {step === 3 && (
          <section className="surface wizard-panel">
            <fieldset className="wizard-field">
              <legend>{w("start")}</legend>
              <div className="wizard-radio">
                {[false, true].map(later => (
                  <label key={String(later)}>
                    <input type="radio" name="wizard-start" checked={later === values.later}
                      onChange={() => update({ later })} />
                    {w(later ? "later" : "now")}
                  </label>
                ))}
              </div>
              {values.later && (
                <input {...control("date")} className="field" type="datetime-local" required
                  aria-label={w("start")} value={values.date} min={localMinute(new Date())}
                  onChange={e => update({ date: e.target.value })} />
              )}
              <small className="muted">{w("localTime", { zone })}</small>
            </fieldset>
            {continuous && (
              <div className="wizard-field">
                <label htmlFor="wizard-duration">{w("duration")}</label>
                <input {...control("duration")} className="field" type="number" min={1} max={720} required inputMode="numeric"
                  value={values.duration} onChange={e => update({ duration: e.target.value })} />
              </div>
            )}
            {kind === "assistant" && (
              <div className="wizard-field">
                <label htmlFor="wizard-budget">{w("budget")}</label>
                <input {...control("budget")} className="field" type="number" min={1} max={1000} required inputMode="numeric"
                  value={values.budget} onChange={e => update({ budget: e.target.value })} />
              </div>
            )}
            <p className="muted">{w("rule." + kind)}</p>
          </section>
        )}

        {step === 4 && (
          <section className="surface wizard-panel">
            <h2>{values.name.trim()}</h2>
            <dl className="wizard-summary">
              <dt>{w("identity")}</dt><dd>{w("workspace")}</dd>
              {kind === "invite" && <><dt>{w("destination")}</dt><dd>{values.destination.trim()}</dd></>}
              <dt>{w(targetLabel[kind])}</dt>
              <dd>
                <details>
                  <summary>{w("count", { n: count })}</summary>
                  <div>{targets.join("\n")}</div>
                </details>
              </dd>
              <dt>{w("start")}</dt>
              <dd>{values.later ? scheduled.toLocaleString(language, { dateStyle: "medium", timeStyle: "short" }) : w("now")} · {zone}</dd>
            </dl>
            {contentLabel && values.content.trim() && (
              <div className="wizard-review-copy">
                <span className="muted">{contentLabel}</span>
                <p>{values.content.trim()}</p>
              </div>
            )}
            <div className="wizard-amount">
              <span>{w("estimate")}</span>
              <strong>{usage}</strong>
              {kind === "assistant" && <strong>{w("perDay", { n: budget })}</strong>}
              <p>{w("rule." + kind)}</p>
            </div>
          </section>
        )}
      </div>

      <footer className="wizard-footer">
        <div className="wizard-width">
          {problem && <p className="error-text" id="wizard-error" role="alert">{problem}</p>}
          <div className="wizard-actions">
            <small className="muted">{w("preview")}</small>
            <button type="button" className="button" disabled={busy} onClick={() => {
              if (step === 2) return close();
              setIssue(null);
              setStep(step - 1);
            }}>
              {step !== 2 && <ArrowLeftRegular aria-hidden />}
              {w(step === 2 ? "cancel" : "previous")}
            </button>
            <button type="submit" className="button primary" disabled={busy}>
              {step === 4 && <SaveRegular aria-hidden />}
              {w(busy ? "saving" : step === 2 ? "next" : step === 3 ? "review" : "save")}
              {step !== 4 && <ArrowRightRegular aria-hidden />}
            </button>
          </div>
        </div>
      </footer>
    </form>
  );
}
