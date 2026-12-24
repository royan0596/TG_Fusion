import { useEffect, useRef, useState } from "react";
import { Dismiss24Regular, Phone24Regular } from "@fluentui/react-icons";
import { useI18n } from "../src/i18n";

// An opt-in, real narrow viewport for reviewing the demo from a wide monitor.
export function PhonePreview() {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [width, setWidth] = useState(390);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (open) dialog.current?.showModal();
  }, [open]);
  const src = new URL(location.href);
  src.searchParams.set("view", "phone");
  return <>
    <button className="button phone-switch" onClick={() => setOpen(true)}>
      <Phone24Regular aria-hidden />{t("web.phone")}
    </button>
    {open && <dialog ref={dialog} className="phone-review" aria-label={t("web.phone")}
      onClose={() => location.reload()}>
      <header>
        <span>{t("web.phone")}</span>
        <select aria-label={t("web.screenWidth")} value={width} onChange={e => setWidth(Number(e.target.value))}>
          {[360, 390, 430, 768].map(value => <option key={value} value={value}>{value} px</option>)}
        </select>
        <button aria-label={t("web.close")} className="icon-button" onClick={() => dialog.current?.close()}><Dismiss24Regular /></button>
      </header>
      <iframe src={src.href} title={t("web.phone")} width={width} />
      <small>{t("web.previewHint")}</small>
    </dialog>}
  </>;
}
