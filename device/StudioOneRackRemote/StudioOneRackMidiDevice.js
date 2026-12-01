include_file("resource://com.presonus.musicdevices/sdk/midiprotocol.js");
include_file("resource://com.presonus.musicdevices/sdk/controlsurfacedevice.js");

const kChannelCount = 32;
const kSysexHeader = [0x7D, 0x52, 0x50]; // 0x7D Educational/Custom + "RP" (Rack Panel)

class TextSysExHandler extends PreSonus.ControlHandler {
    constructor(name, kind, channelIndex) {
        super();
        this.name = name;
        this.kind = kind;
        this.channelIndex = channelIndex;
        this.lastText = "";
    }
    sendValue(value, flags) {
        let text = (value !== null && value !== undefined) ? String(value) : "";
        this.lastText = text;
        this.device.sendTextSysex(this.kind, this.channelIndex, text);
    }
    resend() {
        this.device.sendTextSysex(this.kind, this.channelIndex, this.lastText);
    }
}

class StudioOneRackMidiDevice extends PreSonus.ControlSurfaceDevice {
    constructor() {
        super();
        this.textHandlers = [];
    }
    onInit(hostDevice) {
        super.onInit(hostDevice);
        this.debugLog = false;
        this.textHandlers = [];

        for (let i = 0; i < kChannelCount; i++) {
            let hLabel = new TextSysExHandler("chLabel[" + i + "]", 1, i);
            let hSend0 = new TextSysExHandler("send0Name[" + i + "]", 2, i);
            let hSend1 = new TextSysExHandler("send1Name[" + i + "]", 3, i);
            this.textHandlers.push(hLabel, hSend0, hSend1);
            this.addHandler(hLabel);
            this.addHandler(hSend0);
            this.addHandler(hSend1);
        }
    }
    onMidiOutConnected(state) {
        super.onMidiOutConnected(state);
        if (state) {
            this.hostDevice.invalidateAll();
            this.resendAllText();
        }
    }
    onMidiEvent(status, data1, data2) {
        // Full state sync request from bridge server: 0xBF 0x7F 0x7F
        if (status == 0xBF && data1 == 0x7F && data2 == 0x7F) {
            this.hostDevice.invalidateAll();
            this.resendAllText();
            if (this.midiOutConnected) {
                this.sendMidi(0xBF, 0x7E, 0x7F);
            }
            return true;
        }
        return super.onMidiEvent(status, data1, data2);
    }
    resendAllText() {
        if (!this.midiOutConnected)
            return;
        for (let i = 0; i < this.textHandlers.length; i++) {
            this.textHandlers[i].resend();
        }
    }
    sendTextSysex(kind, channelIndex, text) {
        if (!this.midiOutConnected)
            return;
        let buf = this.sysexSendBuffer;
        buf.begin(kSysexHeader);
        buf.push(kind & 0x7F);
        buf.push(channelIndex & 0x7F);
        let maxLen = Math.min(text.length, 24);
        for (let i = 0; i < maxLen; i++) {
            let code = text.charCodeAt(i);
            buf.push((code >> 12) & 0x0F);
            buf.push((code >> 8) & 0x0F);
            buf.push((code >> 4) & 0x0F);
            buf.push(code & 0x0F);
        }
        buf.end();
        this.sendSysex(buf);
    }
}

function createStudioOneRackDeviceInstance() {
    return new StudioOneRackMidiDevice();
}
