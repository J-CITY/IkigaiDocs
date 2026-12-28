#include "coreModule/core/application.h"
#include "utilsModule/crashReport.h"

#ifdef USE_SDL
#include <SDL3/SDL_main.h>
#endif

#include <cstdio>

namespace {
void UpdateScene(IKIGAI::SCENE_SYSTEM::Scene&, double dt) {
	static bool firstFrame = true;
	if (firstFrame) {
		std::printf("GameModule: first update, dt = %.6f s\n", dt);
		firstFrame = false;
	}
}
}

int main(int argc, char* argv[]) {
	IKIGAI::UTILS::CRASH::install();
	IKIGAI::CORE::PlatformContext platform {};
	platform.game.initialScene = "scenes/multi-light-demo.json";
	platform.game.update = UpdateScene;
	return IKIGAI::CORE::RunApplication(argc, argv, platform);
}
