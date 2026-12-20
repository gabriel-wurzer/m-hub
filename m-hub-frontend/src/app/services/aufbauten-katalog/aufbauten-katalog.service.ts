import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

export interface Aufbau {
  folge: string[];
  anteil: number;
  /** Woher genau dieser Aufbau stammt. Das Etikett der Zelle sagt nur, was in
   *  ihr ueberwiegt; eine Nutzereingabe in einer sonst vermessenen Zelle waere
   *  darin nicht zu erkennen. */
  quelle?: 'gemessen' | 'nutzereingabe' | 'referenz' | 'modell' | string;
}

export interface CatalogCell {
  bauperiode: string;
  ort: string;
  art: string;
  ort_label: string;
  art_label: string;
  /** Woher die Zeile stammt. 'gemessen' ist den elf Vermessungen vorbehalten;
   *  'referenz' ist der KI-Vorschlag fuer ab 2000, 'nutzereingabe' kommt aus
   *  dem Betrieb, 'modell' hat das Markov-Modell ergaenzt. */
  quelle: 'gemessen' | 'nutzereingabe' | 'referenz' | 'modell' | string;
  /** Zeilenzahl je Quelle in dieser Zelle. */
  quellen?: Record<string, number>;
  n: number;
  aufbauten: Aufbau[];
}

export interface CatalogResponse {
  cells: CatalogCell[];
  period_order: string[];
  ort_order: string[];
  art_order: string[];
}

/**
 * Aufbauten-Katalog: typische Schichtfolgen je Bauperiode × Ort × Art.
 * Kommt aus dem Markov-/Referenz-Modell (plausibility-service /catalog).
 */
@Injectable({ providedIn: 'root' })
export class AufbautenKatalogService {
  private readonly url = '/api/aufbauten-katalog';

  constructor(private http: HttpClient) {}

  getCatalog(): Observable<CatalogResponse> {
    return this.http.get<CatalogResponse>(this.url);
  }
}
