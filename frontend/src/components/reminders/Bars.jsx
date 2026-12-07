import React from 'react';
import { cn } from '@/lib/utils';
import { ITEM_ORDER, ITEM_STATES, liveItems } from '@/lib/reminders';

/** Barra apilada proporcional por estado de los MdV. `label` es lo que lee un lector de pantalla. */
export function ProportionBar({ counts, label, className }) {
  const parts = ITEM_ORDER.filter((k) => counts[k] > 0);
  return (
    <div role="img" aria-label={label} className={cn('flex h-2 gap-[3px]', className)}>
      {parts.length === 0
        ? <span className="flex-1 rounded-full bg-slep-line" />
        : parts.map((k) => <span key={k} className="rounded-full" style={{ flex: `${counts[k]} 1 0`, background: ITEM_STATES[k].color }} />)}
    </div>
  );
}

/** Un segmento por MdV (del más resuelto al más pendiente): cuántos faltan se ve sin leer números. */
export function ItemSegments({ reminder, label, className }) {
  const items = [...liveItems(reminder)].sort((a, b) => ITEM_ORDER.indexOf(a.status) - ITEM_ORDER.indexOf(b.status));
  return (
    <div role="img" aria-label={label} className={cn('flex h-[7px] gap-1', className)}>
      {items.map((i) => (
        <span key={i.mdv_id} className="flex-1 rounded-full" style={{ background: ITEM_STATES[i.status]?.color ?? ITEM_STATES.pending.color }} />
      ))}
    </div>
  );
}

/** Texto para lectores de pantalla: «2 aprobados, 1 por revisar…». */
export function countsLabel(counts) {
  const plural = { approved: ['aprobado', 'aprobados'], under_review: ['por revisar', 'por revisar'], rejected: ['rechazado', 'rechazados'],
    pending: ['pendiente', 'pendientes'] };
  return ITEM_ORDER.filter((k) => counts[k] > 0).map((k) => `${counts[k]} ${plural[k][counts[k] === 1 ? 0 : 1]}`).join(', ') || 'sin medios';
}
