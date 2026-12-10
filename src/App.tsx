import React, { useState } from 'react';
import { NavView, OEMKey, ExtractionEngine, AppMode } from './types';
import { OEM_PROFILES } from './data/mockData';
import { Shell } from './components/layout/Shell';
import { ExecutiveWarRoom } from './components/war-room/ExecutiveWarRoom';
import { FinancialExposureView } from './components/pcar/FinancialExposureView';
import { GovernanceView } from './components/governance/GovernanceView';
import { TradeStatView } from './components/tradestat/TradeStatView';

export const App: React.FC = () => {
  const [currentView, setCurrentView] = useState<NavView>('war-room');
  const [selectedOEMKey, setSelectedOEMKey] = useState<OEMKey>('maruti');
  const [extractionEngine, setExtractionEngine] = useState<ExtractionEngine>('fast');
  const [simulationSeed, setSimulationSeed] = useState<number>(42);
  const [latestAnalysisResult, setLatestAnalysisResult] = useState<any | null>(null);
  const [latestOperationalResult, setLatestOperationalResult] = useState<any | null>(null);
  const [appMode, setAppMode] = useState<AppMode>('decision');

  const selectedOEM = OEM_PROFILES[selectedOEMKey];

  return (
    <Shell
      currentView={currentView}
      onSelectView={setCurrentView}
      selectedOEMKey={selectedOEMKey}
      onSelectOEM={setSelectedOEMKey}
      extractionEngine={extractionEngine}
      onSelectEngine={setExtractionEngine}
      simulationSeed={simulationSeed}
      onResetSeed={() => setSimulationSeed((s) => s + 1)}
      appMode={appMode}
      onToggleMode={setAppMode}
    >
      {currentView === 'war-room' && (
        <ExecutiveWarRoom
          selectedOEM={selectedOEM}
          simulationSeed={simulationSeed}
          onAnalysisComplete={setLatestAnalysisResult}
          latestAnalysisResult={latestAnalysisResult}
          onOperationalSimComplete={setLatestOperationalResult}
          appMode={appMode}
          onToggleMode={setAppMode}
        />
      )}
      {currentView === 'financial-exposure' && (
        <FinancialExposureView
          selectedOEM={selectedOEM}
          onSelectOEM={setSelectedOEMKey}
          simulationSeed={simulationSeed}
          latestAnalysisResult={latestAnalysisResult}
        />
      )}
      {currentView === 'governance' && (
        <GovernanceView
          latestAnalysisResult={latestAnalysisResult}
          latestOperationalResult={latestOperationalResult}
        />
      )}
      {currentView === 'tradestat' && <TradeStatView />}
    </Shell>
  );
};

export default App;
