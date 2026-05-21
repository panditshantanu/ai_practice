import { Routes } from '@angular/router';
import { ScratchpadPage } from './pages/scratchpad/scratchpad.page';

export const routes: Routes = [
  { path: '', redirectTo: 'scratchpad', pathMatch: 'full' },
  { path: 'scratchpad', component: ScratchpadPage },
  { path: '**', redirectTo: 'scratchpad' },
];
