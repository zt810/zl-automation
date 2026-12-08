// zca-js 2.4.0 ships an extensionless `export * from "./dist"` declaration
// that TypeScript NodeNext cannot resolve. Runtime exports are present; this
// local declaration describes the public API used by this Gateway.
declare module "zca-js" {
  export enum ThreadType {
    User = 0,
    Group = 1,
  }

  export enum LoginQRCallbackEventType {
    QRCodeGenerated = 0,
    QRCodeExpired = 1,
    QRCodeScanned = 2,
    QRCodeDeclined = 3,
    GotLoginInfo = 4,
  }

  export type LoginQRCallbackEvent =
    | {
        type: LoginQRCallbackEventType.QRCodeGenerated;
        data: { code: string; image: string; token: string };
        actions: { saveToFile: (qrPath?: string) => Promise<unknown>; retry: () => unknown; abort: () => unknown };
      }
    | {
        type: LoginQRCallbackEventType.QRCodeExpired;
        data: null;
        actions: { retry: () => unknown; abort: () => unknown };
      }
    | {
        type: LoginQRCallbackEventType.QRCodeScanned;
        data: { avatar: string; display_name: string };
        actions: { retry: () => unknown; abort: () => unknown };
      }
    | {
        type: LoginQRCallbackEventType.QRCodeDeclined;
        data: { code: string };
        actions: { retry: () => unknown; abort: () => unknown };
      }
    | {
        type: LoginQRCallbackEventType.GotLoginInfo;
        data: { cookie: unknown[]; imei: string; userAgent: string };
        actions: null;
      };

  export type ZaloGroupInfo = {
    groupId: string;
    name: string;
    memberIds?: string[];
    currentMems?: Array<{ id: string; dName?: string; zaloName?: string }>;
    totalMember?: number;
  };

  export class Zalo {
    constructor(options?: { selfListen?: boolean; checkUpdate?: boolean; logging?: boolean });
    loginQR(
      options?: { userAgent?: string; language?: string; qrPath?: string },
      callback?: (event: LoginQRCallbackEvent) => unknown,
    ): Promise<any>;
  }
}
