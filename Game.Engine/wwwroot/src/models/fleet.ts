/**
 * @file Multi-ship fleet container, captain nametag, and chat balloon controller.
 * @module models/fleet
 */

import { getPlotly } from "../ui/plotlySubset";
import { Settings } from "../ui/settings";
import * as PIXI from "pixi.js";
import type { CustomContainer } from "../rendering/customContainer";
import type { Ship } from "./ship";
import type { Cache, GroupState } from "./cache";
import type { Interpolator } from "../rendering/interpolator";
import type { Camera } from "../rendering/camera";

const FLEET_FONT_FAMILY = "Exo 2";
const FLEET_NAME_FONT_SIZE = 14;

/** Shared immutable style for fleet captain nametags (4x supersampled for crisp downscaling). */
export const FLEET_NAME_STYLE = new PIXI.TextStyle({
  fontFamily: [FLEET_FONT_FAMILY, "NotoColorEmoji"],
  fontSize: FLEET_NAME_FONT_SIZE * 4,
  fill: 0xffffff,
  stroke: "black",
  strokeThickness: 8,
});

/** Shared immutable style for lazy-created fleet chat balloons. */
export const FLEET_CHAT_STYLE = new PIXI.TextStyle({
  fontFamily: "FontAwesome",
  fontSize: FLEET_NAME_FONT_SIZE,
  fill: 0xffffff,
});

/**
 * Controller managing a collection of ships belonging to a single player fleet.
 *
 * @remarks
 * Renders the fleet captain's username label (`PIXI.Text`), in-game speech chat balloons,
 * and handles Plotly telemetry integration for physics calibration debugging.
 */
export class Fleet {
  /** Root game rendering container. */
  container: CustomContainer;
  /** Player nickname caption. */
  caption?: string | null;
  /** Active constituent ships belonging to this fleet. */
  ships: Ship[];
  /** Authoritative group ID. */
  ID: number;
  /** PixiJS text display object for player nickname. */
  text: PIXI.Text;
  /** Lazily instantiated PixiJS text display object for chat message balloon. */
  textChat: PIXI.Text | null;
  /** Current chat bubble text string, or `null` if none active. */
  chat?: string | null;
  /** Telemetry plot data payload if enabled for debugging. */
  plotly?: { data: any; layout: any } | null;
  /** Whether Plotly is currently rendering into the debug container. */
  usingPlotly = false;

  /**
   * Constructs a Fleet controller and registers nametag and chat text objects on the stage.
   *
   * @param container - Root game rendering container.
   * @param _cache - Optional entity cache reference.
   */
  constructor(container: CustomContainer, _cache?: Cache) {
    this.container = container;
    this.caption = null;
    this.ships = [];
    this.ID = 0;
    this.text = new PIXI.Text("", FLEET_NAME_STYLE);
    this.text.scale.x = 0.25;
    this.text.scale.y = 0.25;
    this.text.parentGroup = this.container.bodyGroup;
    this.text.zOrder = 350;
    this.text.anchor.set(0.5, 0.5);
    this.text.position.x = 0;
    this.text.position.y = 0;
    this.text.visible = false;

    this.textChat = null;
    this.chat = null;
    this.plotly = null;

    this.container.addChild(this.text);
  }

  private ensureTextChat(): PIXI.Text {
    if (!this.textChat) {
      const chatText = new PIXI.Text("", FLEET_CHAT_STYLE);
      chatText.parentGroup = this.container.bodyGroup;
      chatText.zOrder = 351;
      chatText.anchor.set(0.5, 0.5);
      chatText.position.x = this.text.position.x;
      chatText.position.y = this.text.position.y - 200;
      chatText.visible = false;
      this.container.addChild(chatText);
      this.textChat = chatText;
    }
    return this.textChat;
  }

  /**
   * Adds a ship instance to this fleet's membership.
   *
   * @param ship - Ship to register.
   */
  addShip(ship: Ship): void {
    this.ships.push(ship);
    ship.fleet = this;
  }

  /**
   * Removes a ship instance from this fleet's membership.
   *
   * @param ship - Ship to remove.
   */
  removeShip(ship: Ship): void {
    const idx = this.ships.indexOf(ship);
    if (idx === -1) return;
    const last = this.ships.length - 1;
    if (idx !== last) {
      this.ships[idx] = this.ships[last]!;
    }
    this.ships.pop();
  }

  /**
   * Ingests group update data from server snapshot (customData, caption, chat).
   *
   * @param groupUpdate - Group state payload.
   * @param myFleetID - Local player's own fleet ID.
   */
  update(groupUpdate: GroupState, myFleetID: number): void {
    this.caption = groupUpdate.Caption ?? null;
    this.ID = groupUpdate.ID;

    if (groupUpdate.CustomData && typeof groupUpdate.CustomData === "object") {
      const customData = groupUpdate.CustomData as Record<string, any>;
      if (customData["chat"]) this.chat = String(customData["chat"]);
      else this.chat = null;

      if (customData["plotly"]) this.plotly = customData["plotly"];
      else this.plotly = null;
    }

    if (this.plotly && this.ID === myFleetID && this.container.plotly) {
      if (!this.container.plotly.used) {
        this.container.plotly.used = true;
        this.usingPlotly = true;
        console.log("setting plotly use");
      }
      getPlotly().then((Plotly) => {
        if (this.usingPlotly && this.container.plotly && this.plotly) {
          Plotly.react(
            this.container.plotly,
            this.plotly.data,
            this.plotly.layout,
            {
              displayModeBar: false,
              staticPlot: true,
            },
          );
        }
      });
    }

    if (this.usingPlotly && this.ID !== myFleetID) {
      if (this.container.plotly) {
        this.container.plotly.used = false;
      }
      this.usingPlotly = false;
    }
  }

  /**
   * Updates centroid positioning of nametag and chat text relative to all alive fleet ships.
   *
   * @param time - Authoritative render timestamp in milliseconds.
   * @param interpolator - Kinematic interpolation service.
   * @param myFleetID - Local player's fleet ID.
   * @param isSpectating - Whether client is currently in spectator mode.
   * @param camera - Optional camera for frustum culling.
   */
  preRender(
    time: number,
    interpolator: Interpolator,
    myFleetID: number,
    isSpectating: boolean,
    camera?: Camera,
  ): void {
    if (this.ships.length > 0 && (this.ID !== myFleetID || isSpectating)) {
      let accX = 0,
        accY = 0,
        count = 0;

      for (let i = 0; i < this.ships.length; i++) {
        const ship = this.ships[i];
        if (ship && ship.body) {
          const posX =
            ship.lastPosition.x !== 0 || ship.lastPosition.y !== 0
              ? ship.lastPosition.x
              : (ship.body.Position?.x ?? ship.body.OriginalPosition.x);
          const posY =
            ship.lastPosition.x !== 0 || ship.lastPosition.y !== 0
              ? ship.lastPosition.y
              : (ship.body.Position?.y ?? ship.body.OriginalPosition.y);
          accX += posX;
          accY += posY;
          count++;
        }
      }

      if (count > 0) {
        const posX = accX / count;
        const posY = accY / count;
        const inView = !camera || camera.isWorldPointInView(posX, posY, 350);

        const showName =
          Settings.namesEnabled && inView && Boolean(this.caption);
        if (this.text.visible !== showName) {
          this.text.visible = showName;
        }
        if (showName) {
          if (this.text.text !== this.caption) {
            this.text.text = this.caption!;
          }
          this.text.position.x = posX;
          this.text.position.y = posY;
        }

        if (this.chat && inView) {
          const chatText = this.ensureTextChat();
          if (chatText.text !== this.chat) {
            chatText.text = this.chat;
          }
          chatText.position.x = posX;
          chatText.position.y = posY - 200;
          if (!chatText.visible) chatText.visible = true;
        } else if (this.textChat && this.textChat.visible) {
          this.textChat.visible = false;
        }
      } else {
        if (this.text.visible) this.text.visible = false;
        if (this.textChat && this.textChat.visible) {
          this.textChat.visible = false;
        }
      }
    } else {
      if (this.text.visible) this.text.visible = false;
      if (this.textChat && this.textChat.visible) {
        this.textChat.visible = false;
      }
    }
  }

  /**
   * Cleans up nametag, chat bubble, and Plotly resources from the scene.
   */
  destroy(): void {
    this.container.removeChild(this.text);
    this.text.destroy({ children: true, texture: true, baseTexture: true });
    if (this.textChat) {
      this.container.removeChild(this.textChat);
      this.textChat.destroy({
        children: true,
        texture: true,
        baseTexture: true,
      });
      this.textChat = null;
    }
    if (this.usingPlotly) {
      if (this.container.plotly) {
        this.container.plotly.used = false;
      }
      console.log("unsetting plotly use");
    }
  }
}
