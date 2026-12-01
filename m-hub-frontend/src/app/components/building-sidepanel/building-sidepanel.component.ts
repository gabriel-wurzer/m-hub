import { Component, EventEmitter, Input, OnChanges, OnDestroy, OnInit, Output, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { Router } from '@angular/router';
import { forkJoin, map, Observable, of, skip, Subscription } from 'rxjs';
import { Building, UserBuilding } from '../../models/building';
import { Period, PeriodLabels } from '../../enums/period.enum';
import { Usage, UsageLabels } from '../../enums/usage.enum';
import { MatIconModule } from '@angular/material/icon';
import { MatButtonModule } from '@angular/material/button';
import { MatDividerModule } from '@angular/material/divider';
import { MatListModule } from '@angular/material/list';
import { EChartsOption } from 'echarts';
import { NgxEchartsModule } from 'ngx-echarts';
import { MdabMaterialGroup } from '../../enums/mdab-material-group.enum';
import { materialPieData } from '../../utils/material-group-colors';
import { usagePieEntry } from '../../utils/usage-colors';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { DocumentListComponent } from "../document-list/document-list.component";
import { BreakpointObserver } from '@angular/cdk/layout';
import { BuildingService } from '../../services/building/building.service';
import { MatTooltipModule } from '@angular/material/tooltip';
import { UserService } from '../../services/user/user.service';
import { AuthenticationService } from '../../services/authentication/authentication.service';
import { EntityContext } from '../../models/entity-context';
import { UserBuildingButtonComponent } from '../buttons/user-building-button/user-building-button.component';
import { DataSourceNoteComponent } from '../data-source-note/data-source-note.component';

@Component({
  selector: 'app-building-sidepanel',
  standalone: true,
  imports: [
    CommonModule, 
    MatIconModule, 
    MatButtonModule, 
    MatDividerModule,
    MatListModule, 
    MatProgressSpinnerModule, 
    MatTooltipModule,
    NgxEchartsModule, 
    DocumentListComponent,
    UserBuildingButtonComponent,
    DataSourceNoteComponent
  ],
  templateUrl: './building-sidepanel.component.html',
  styleUrl: './building-sidepanel.component.scss'
})
export class BuildingSidepanelComponent implements OnInit, OnChanges, OnDestroy {
  @Input() building: Building | null = null;
  @Output() closePanel = new EventEmitter<void>();

  // @Output() openStructureView = new EventEmitter<Building>();
  @Output() openStructureView = new EventEmitter<EntityContext>();
  @Output() openEditView = new EventEmitter<UserBuilding>();

  errorMessage = '';
  skipFetchDocuments = false;

  periodOptions = Object.values(Period).filter(value => typeof value === 'number') as number[];
  periodLabels = PeriodLabels;

  usageOptions = Object.values(Usage).filter(value => typeof value === 'number') as number[];
  usageLabels = UsageLabels;

  usagePieChartOptions: EChartsOption = {};
  materialsPieChartOptions: EChartsOption = {};

  isBuildingAdded = false;
  isLoading = false; 
  isMobile = false;

  isLoggedIn$: Observable<boolean>;

  private authSubscription: Subscription | undefined;

  constructor(
    private authService: AuthenticationService,
    private buildingService: BuildingService,
    private userService: UserService,
    public router: Router,
    private breakpointObserver: BreakpointObserver
  ) {
    this.isLoggedIn$ = this.authService.getUser$().pipe(
      map(user => !!user)
    );
  }

  ngOnInit(): void {
    if (!this.building) return;

    this.breakpointObserver.observe(['(max-width: 800px)']).subscribe(result => {
      this.isMobile = result.matches;
    });

    this.authSubscription = this.authService.getUser$()
    .pipe(skip(1))
    .subscribe(user => {
      if (this.building && this.building.bw_geb_id) {
        console.log('[Building Info] Auth state changed. Relaoding building data...');
        this.fetchBuildingData(this.building.bw_geb_id);
      }
    });
  }

  ngOnChanges(changes: SimpleChanges) {
    if (changes['building'] && this.building) {
      this.fetchBuildingData(this.building.bw_geb_id);
    }
  }

  ngOnDestroy(): void {
    // Clean up subscription to prevent memory leaks
    if (this.authSubscription) {
      this.authSubscription.unsubscribe();
    }
  }
  
  get periodLabel(): string {
    if (this.building && this.building.bp_best_guess != null){
      const bpValue = Number(this.building.bp_best_guess);
      return (!isNaN(bpValue) && this.periodLabels[bpValue]) ? this.periodLabels[bpValue] : 'unbekannt';
    }
    //fallback to old bp list - deprecated    
    if (this.building && this.building.bp) {
      const bpValues = this.building.bp.split(',').map(val => val.trim());
      const labels = bpValues.map(bpStr => {
        const bpValue = Number(bpStr);
        return (!isNaN(bpValue) && this.periodLabels[bpValue]) ? this.periodLabels[bpValue] : 'unbekannt';
      });
      return labels.join(', ');
    }
    return 'unbekannt';
  }
  
  get usageLabel(): string {
    if (this.building && this.building.dom_nutzung != null) {
      return this.usageLabels[this.building.dom_nutzung] || 'unbekannt';
    }
    return 'unbekannt';
  }

  updateUsagePieChart() {
    if (!this.building) return;

    const usageData = [
      usagePieEntry(Usage.WOHNEN, this.building.m2bgf_use1),
      usagePieEntry(Usage.GEMISCHT, this.building.m2bgf_use2),
      usagePieEntry(Usage.INDUSTRIE, this.building.m2bgf_use3),
      usagePieEntry(Usage.SONSTIGES, this.building.m2bgf_use4)
    ].filter(entry => entry.value > 0);

    this.usagePieChartOptions = {
      title: {
        left: 'center',
        text: 'Bruttogrundfläche',
        subtext: 'nach Nutzungen',
        subtextStyle: {
          fontSize: 14
        }
      },
      tooltip: {
        trigger: 'item',
        confine: true,
        formatter: (params: any) => {
          return `${params.marker} ${params.name}: <b>${params.value} m&sup2;</b>`;
        },
        textStyle: {
          fontSize: 15
        },
      },
      legend: {
        orient: 'vertical',
        top: 'bottom',
        left: 'right',
        selectedMode: false
      },
      series: [
        {
          name: 'Nutzungen',
          type: 'pie',
          radius: '60%',
          data: usageData,
          label: {
            show: false
          },
          emphasis: {
            itemStyle: {
              shadowBlur: 10,
              shadowOffsetX: 0,
              shadowColor: 'rgba(0, 0, 0, 0.5)'
            }
          }
        }
      ]
    };
  }

  updateMaterialsPieChart() {
    if (!this.building) return;

    const materials = materialPieData([
      { value: this.building.bmg1, name: MdabMaterialGroup.mg_1 },
      { value: this.building.bmg2, name: MdabMaterialGroup.mg_2 },
      { value: this.building.bmg3, name: MdabMaterialGroup.mg_3 },
      { value: this.building.bmg4, name: MdabMaterialGroup.mg_4 },
      { value: this.building.bmg5, name: MdabMaterialGroup.mg_5 },
      { value: this.building.bmg6, name: MdabMaterialGroup.mg_6 },
      { value: this.building.bmg7, name: MdabMaterialGroup.mg_7 },
      { value: this.building.bmg8, name: MdabMaterialGroup.mg_8 },
      { value: this.building.bmg9, name: MdabMaterialGroup.mg_9 }
    ]);

    this.materialsPieChartOptions = {
      title: {
        left: 'center',
        text: 'Baumaterialgruppen',
      },
      tooltip: {
        trigger: 'item',
        confine: true,
        formatter: (params: any) => {
          const roundedValue = Number(params.value).toFixed(2);
          return `${params.marker} ${params.name}: <b>${roundedValue} t</b>`;
        },
        textStyle: {
          fontSize: 15
        },
      },
      legend: {
        orient: 'vertical',
        top: 'bottom',
        left: 'right',
        selectedMode: false,
        type: 'scroll',
        height: 110,
        pageButtonPosition: 'start',
        pageIconSize: 11,
        data: materials.legend,
      },
      series: [
        {
          name: 'Baumaterialgruppen',
          type: 'pie',
          radius: '60%',
          center: ['50%', '38%'],
          data: materials.data,
          label: {
            show: false
          },
          emphasis: {
            itemStyle: {
              shadowBlur: 10,
              shadowOffsetX: 0,
              shadowColor: 'rgba(0, 0, 0, 0.5)'
            }
          }
        }
      ]
    };
  }

  fetchBuildingData(buildingId: string): void {
    this.isLoading = true;
    this.errorMessage = '';
    this.skipFetchDocuments = false;

    const userBuildingRequest$ = this.authService.isLoggedIn() 
        ? this.userService.getUserBuilding(buildingId) 
        : of(null);

    forkJoin({
      baseBuilding: this.buildingService.getBuildingById(buildingId),
      userBuilding: userBuildingRequest$
    }).subscribe({
      next: (results) => {

        // Store flag for UI state
        this.isBuildingAdded = !!results.userBuilding;

        const mergedBuilding: Building = {
          ...results.baseBuilding,
          userBuilding: results.userBuilding ?? undefined
        };

        this.building = mergedBuilding;
        
        this.updateUsagePieChart();
        this.updateMaterialsPieChart();

        this.isLoading = false;
        this.skipFetchDocuments = false; // Now ready to load docs
      },
      error: (err) => {
        this.errorMessage = 'Fehler beim Laden der Gebäudedaten.';
        console.error(this.errorMessage, err);
        
        this.isBuildingAdded = false;
        this.isLoading = false;
        this.skipFetchDocuments = true; // Prevent doc loading on error
      }
    });
  }

  openStructureViewPanel() {
    if (this.building && this.building.bw_geb_id) {
      
      // Create the Context Object
      const context: EntityContext = {
        id: this.building.bw_geb_id,
        type: 'building'
      };

      console.log('Opening Structure View for:', context);
      this.openStructureView.emit(context);
    }
  }


  onClose() {
    this.closePanel.emit();
  }

  onEditBuildingRequested(userBuilding: UserBuilding): void {
    this.openEditView.emit(userBuilding);
  }

  isOnMap(): boolean {
    return this.router.url === '/karte';
  }
}
