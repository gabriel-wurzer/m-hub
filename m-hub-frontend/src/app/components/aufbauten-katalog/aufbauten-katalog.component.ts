import { Component, Input, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute } from '@angular/router';
import { finalize } from 'rxjs';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { MatTooltipModule } from '@angular/material/tooltip';

import {
  AufbautenKatalogService,
  CatalogCell,
  CatalogResponse
} from '../../services/aufbauten-katalog/aufbauten-katalog.service';

interface Chapter {
  period: string;
  cells: CatalogCell[];
}

/**
 * Aufbauten-Katalog — das "errechnete Buch": pro Bauperiode (Kapitel) × Lage × Bauteil
 * die typischen Schichtfolgen mit Anteil. Ebene ganz Wien (ohne periodsFilter) oder
 * gefiltert auf einzelne Perioden (Gebäude / eigener Bestand).
 */
@Component({
  selector: 'app-aufbauten-katalog',
  standalone: true,
  imports: [
    CommonModule,
    MatButtonModule,
    MatIconModule,
    MatProgressSpinnerModule,
    MatTooltipModule
  ],
  templateUrl: './aufbauten-katalog.component.html',
  styleUrl: './aufbauten-katalog.component.scss'
})
export class AufbautenKatalogComponent implements OnInit {
  /** Auf diese Bauperioden beschränken (für Gebäude/Bestand); leer = ganz Wien. */
  @Input() periodsFilter: string[] | null = null;
  /** Überschrift überschreibbar (z.B. "… – dieses Gebäude"). */
  @Input() heading = 'Aufbauten-Katalog';
  @Input() subheading =
    'Typische Schichtfolgen je Bauperiode, Lage und Bauteil — aus den Materialdaten des Wiener Gebäudebestands errechnet (m-hub).';

  chapters: Chapter[] = [];
  isLoading = false;
  errorMessage = '';

  private response: CatalogResponse | null = null;

  constructor(
    private katalog: AufbautenKatalogService,
    private route: ActivatedRoute
  ) {}

  ngOnInit(): void {
    // Ebene aus Query-Params, wenn nicht per @Input gesetzt (Route /katalog?bp=…&titel=…).
    const qp = this.route.snapshot.queryParamMap;
    const bp = qp.get('bp');
    if (this.periodsFilter == null && bp) {
      this.periodsFilter = bp.split(',').map(s => s.trim()).filter(Boolean);
    }
    const titel = qp.get('titel');
    if (titel) {
      this.heading = `Aufbauten-Katalog — ${titel}`;
      this.subheading =
        `Typische Schichtfolgen je Bauperiode, Lage und Bauteil (${titel}).`;
    }
    this.load();
  }

  load(): void {
    this.isLoading = true;
    this.errorMessage = '';
    this.katalog.getCatalog()
      .pipe(finalize(() => (this.isLoading = false)))
      .subscribe({
        next: res => {
          this.response = res;
          this.buildChapters(res);
        },
        error: () => {
          this.errorMessage = 'Aufbauten-Katalog konnte nicht geladen werden.';
        }
      });
  }

  pct(anteil: number): string {
    return (anteil * 100).toLocaleString('de-AT', {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1
    });
  }

  orientationHint(art: string): string {
    return art === 'FB' || art === 'D'
      ? 'oben → unten'
      : 'innen → außen';
  }

  downloadCsv(): void {
    if (!this.response) return;
    const sep = ';';
    const lines: string[] = [
      'Aufbauten-Katalog — typische Schichtfolgen (m-hub)',
      '',
      ['Bauperiode', 'Lage', 'Bauteil', 'Quelle', 'Anteil [%]', 'Aufbau (Schichtfolge)'].join(sep)
    ];
    for (const ch of this.chapters) {
      for (const cell of ch.cells) {
        for (const a of cell.aufbauten) {
          lines.push([
            ch.period,
            cell.ort_label,
            cell.art_label,
            this.quelleLabel(a.quelle ?? cell.quelle),
            this.pct(a.anteil),
            a.folge.join(' → ')
          ].join(sep));
        }
      }
    }
    const csv = '﻿' + lines.join('\r\n') + '\r\n';
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'aufbauten-katalog.csv';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  private buildChapters(res: CatalogResponse): void {
    const allow = this.periodsFilter ? new Set(this.periodsFilter) : null;
    const byPeriod = new Map<string, CatalogCell[]>();
    for (const cell of res.cells) {
      if (allow && !allow.has(cell.bauperiode)) continue;
      const list = byPeriod.get(cell.bauperiode) ?? [];
      list.push(cell);
      byPeriod.set(cell.bauperiode, list);
    }
    this.chapters = res.period_order
      .filter(p => byPeriod.has(p))
      .map(period => ({ period, cells: byPeriod.get(period)! }));
  }

  /** Beschriftung des Quellen-Badges. Vier Werte, nicht zwei: vorher stand an
   *  jeder Zelle "gemessen", die nicht vom Modell kam, also auch an der
   *  ab-2000-Referenz, die nie jemand vermessen hat. */
  quelleLabel(quelle: string): string {
    switch (quelle) {
      case 'gemessen': return 'gemessen';
      case 'modell': return 'Modell';
      case 'referenz': return 'Referenz';
      case 'nutzereingabe': return 'Nutzereingabe';
      // Alles Unbekannte ist ausdruecklich NICHT "gemessen". Genau diese
      // Grosszuegigkeit war der urspruengliche Fehler: was nicht als Modell
      // erkannt wurde, galt als Messung.
      default: return 'unbekannte Quelle';
    }
  }
}
