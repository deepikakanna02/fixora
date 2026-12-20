import { useEffect, useLayoutEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import gsap from 'gsap';
import { X } from 'lucide-react';
import { EASE, prefersReducedMotion } from '../lib/motion';

const FOCUSABLE = 'a[href], button:not([disabled]), textarea, input, select, [tabindex]:not([tabindex="-1"])';

/**
 * Glass modal. Grows out of the element that opened it (originRect), traps
 * focus, closes on Escape or a click outside, and gives focus back on close.
 */
export default function Dialog({ title, subtitle, onClose, originRect, children, wide = false, labelledBy }) {
  const panel = useRef(null);
  const backdrop = useRef(null);
  const returnTo = useRef(document.activeElement);
  const closing = useRef(false);

  const close = () => {
    if (closing.current) return;
    closing.current = true;
    if (prefersReducedMotion()) {
      onClose();
      return;
    }
    gsap.to(panel.current, { opacity: 0, scale: 0.97, y: 6, duration: 0.16, ease: 'power2.in' });
    gsap.to(backdrop.current, { opacity: 0, duration: 0.18, onComplete: onClose });
  };

  useLayoutEffect(() => {
    const el = panel.current;
    if (prefersReducedMotion()) return;
    const r = el.getBoundingClientRect();
    let from = { opacity: 0, scale: 0.96, y: 8 };
    if (originRect) {
      // Start from the row that was clicked: offset and slightly squashed.
      from = {
        opacity: 0,
        scale: 0.94,
        x: originRect.left + originRect.width / 2 - (r.left + r.width / 2),
        y: originRect.top + originRect.height / 2 - (r.top + r.height / 2),
      };
    }
    gsap.fromTo(el, from, { opacity: 1, scale: 1, x: 0, y: 0, duration: 0.42, ease: EASE });
    gsap.fromTo(backdrop.current, { opacity: 0 }, { opacity: 1, duration: 0.24, ease: EASE });
  }, [originRect]);

  useEffect(() => {
    const el = panel.current;
    (el.querySelector('[data-autofocus]') || el).focus();
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        close();
      }
      if (e.key === 'Tab') {
        const items = [...el.querySelectorAll(FOCUSABLE)].filter((n) => n.offsetParent !== null);
        if (!items.length) return;
        const first = items[0];
        const last = items[items.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener('keydown', onKey);
    document.documentElement.classList.add('has-dialog');
    const back = returnTo.current;
    return () => {
      document.removeEventListener('keydown', onKey);
      document.documentElement.classList.remove('has-dialog');
      back?.focus?.();
    };
    // close is stable enough for the lifetime of the dialog
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return createPortal(
    <div className="dialog-layer">
      <div ref={backdrop} className="dialog-backdrop" onClick={close} aria-hidden="true" />
      <div
        ref={panel}
        className={`dialog glass ${wide ? 'dialog--wide' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy || 'dialog-title'}
        tabIndex={-1}
        data-lenis-prevent
      >
        <header className="dialog-head">
          <div>
            <h2 id={labelledBy || 'dialog-title'} className="dialog-title">{title}</h2>
            {subtitle && <div className="dialog-sub">{subtitle}</div>}
          </div>
          <button type="button" className="icon-btn" onClick={close} aria-label="Close">
            <X size={18} strokeWidth={1.75} aria-hidden="true" />
          </button>
        </header>
        <div className="dialog-body">{children}</div>
      </div>
    </div>,
    document.body,
  );
}
