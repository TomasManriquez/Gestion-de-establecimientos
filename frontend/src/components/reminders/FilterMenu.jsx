import React from 'react';
import { ChevronDown } from 'lucide-react';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

/**
 * Filtro «Etiqueta ▾»: la propia palabra abre la lista (teclado y lector de pantalla los da Radix). Con un valor
 * elegido lo muestra en azul, acortado con «…» si es largo (el nombre completo va en `title`).
 */
export default function FilterMenu({ label, value, onChange, options, allLabel = 'Todos' }) {
  const current = options.find((o) => o.value === value);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button"
          className="inline-flex min-h-11 items-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 text-sm text-slep-muted transition-colors hover:bg-sky-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-sky-50 motion-reduce:transition-none">
          {label}
          {current && <b className="max-w-28 truncate font-bold text-slep-blue" title={current.label}>{current.label}</b>}
          <ChevronDown className="size-4" aria-hidden="true" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="max-h-72 min-w-52 max-w-[min(20rem,calc(100vw-2rem))] overflow-y-auto">
        <DropdownMenuRadioGroup value={value} onValueChange={onChange} aria-label={label}>
          <DropdownMenuRadioItem value="all" className="min-h-11">{allLabel}</DropdownMenuRadioItem>
          {options.map((o) => <DropdownMenuRadioItem key={o.value} value={o.value} className="min-h-11 break-words">{o.label}</DropdownMenuRadioItem>)}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
