import React from 'react';
import { NOTE_MAX } from '@/lib/reminders';

/** Anillo de caracteres: se llena hacia el tope y se vuelve rojo al acercarse. */
export default function CharRing({ used }) {
  const pct = Math.min(used / NOTE_MAX, 1);
  return (
    <svg width="26" height="26" viewBox="0 0 26 26" role="img" aria-label={`${used} de ${NOTE_MAX} caracteres`}
      className="absolute bottom-3.5 right-3 -rotate-90">
      <circle cx="13" cy="13" r="10" fill="none" stroke="#d7e8f1" strokeWidth="3" />
      <circle cx="13" cy="13" r="10" fill="none" stroke={used >= NOTE_MAX - 20 ? '#be123c' : '#0872b8'} strokeWidth="3" strokeLinecap="round"
        strokeDasharray="62.8" strokeDashoffset={62.8 * (1 - pct)} className="transition-[stroke-dashoffset] duration-300 motion-reduce:transition-none" />
    </svg>
  );
}
