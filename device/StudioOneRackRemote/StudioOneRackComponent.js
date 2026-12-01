include_file("resource://com.presonus.musicdevices/sdk/controlsurfacecomponent.js");

class StudioOneRackComponent extends PreSonus.ControlSurfaceComponent {
    onInit(hostComponent) {
        super.onInit(hostComponent);
        this.debugLog = false;
    }
}

function createStudioOneRackComponentInstance() {
    return new StudioOneRackComponent();
}
