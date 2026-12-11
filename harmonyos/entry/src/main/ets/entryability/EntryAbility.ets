import { AbilityConstant, Configuration, ConfigurationConstant, UIAbility, Want } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { hilog } from '@kit.PerformanceAnalysisKit';

const DOMAIN_ID: number = 0x5A4A;

export default class EntryAbility extends UIAbility {
  private syncSystemColorMode(colorMode?: ConfigurationConstant.ColorMode): void {
    const isDark = colorMode === ConfigurationConstant.ColorMode.COLOR_MODE_DARK;
    AppStorage.setOrCreate('sysDarkMode', isDark);
  }

  onCreate(_want: Want, _launchParam: AbilityConstant.LaunchParam): void {
    hilog.info(DOMAIN_ID, 'ZhiJuanStudio', '%{public}s', 'EntryAbility onCreate');
    this.syncSystemColorMode(this.context.config?.colorMode);
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    this.syncSystemColorMode(this.context.config?.colorMode);
    windowStage.getMainWindow().then((win: window.Window): void => {
      win.setWindowLayoutFullScreen(false);
    }).catch((): void => {});

    windowStage.loadContent('pages/Index', (err): void => {
      if (err && err.code) {
        hilog.error(DOMAIN_ID, 'ZhiJuanStudio', 'Failed to load Index: %{public}s', JSON.stringify(err));
      }
    });
  }

  onConfigurationUpdate(newConfig: Configuration): void {
    this.syncSystemColorMode(newConfig.colorMode);
    hilog.info(DOMAIN_ID, 'ZhiJuanStudio', '%{public}s', 'Configuration updated');
  }
}
