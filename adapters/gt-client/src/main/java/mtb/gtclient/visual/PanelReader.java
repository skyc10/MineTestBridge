package mtb.gtclient.visual;

import com.cleanroommc.modularui.api.widget.IWidget;
import com.cleanroommc.modularui.screen.ModularScreen;
import com.cleanroommc.modularui.widget.sizer.Area;
import com.cleanroommc.modularui.widgets.AbstractCycleButtonWidget;
import com.cleanroommc.modularui.widgets.ButtonWidget;
import com.cleanroommc.modularui.widgets.ProgressWidget;
import com.cleanroommc.modularui.widgets.slot.FluidSlot;
import com.cleanroommc.modularui.widgets.slot.ItemSlot;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import gregtech.api.interfaces.metatileentity.IMetaTileEntity;
import java.util.ArrayDeque;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.Set;

import static mtb.gtclient.Furnace.require;

/** Selected public MUI2 fields only. No private reflection, tooltips, chat, arbitrary widget text or input. */
final class PanelReader {
    private static final int MAX_NODES = 256;
    private static final int MAX_CONTROLS = 64;

    private PanelReader() {}

    static void describe(ModularScreen screen, IMetaTileEntity furnace, JsonObject out) {
        String title = furnace.getLocalName();
        if (title != null) {
            out.addProperty("title", title.substring(0, Math.min(120, title.length())).replaceAll("[\\p{Cntrl}]", ""));
            out.addProperty("titleSource", "IMetaTileEntity.getLocalName");
        }
        Area panel = screen.getMainPanel().getArea();
        require(panel.width > 0 && panel.height > 0, "GT_GUI_NOT_READY", "The panel has not been laid out");
        out.add("panelBounds", rectangle(panel));
        JsonArray controls = new JsonArray();
        Set<IWidget> seen = Collections.newSetFromMap(new IdentityHashMap<IWidget,Boolean>());
        ArrayDeque<IWidget> queue = new ArrayDeque<>();
        queue.add(screen.getMainPanel());
        boolean truncated = false;
        int progress = 0, slots = 0, buttons = 0;
        while (!queue.isEmpty()) {
            IWidget widget = queue.removeFirst();
            if (!seen.add(widget) || !widget.isEnabled()) continue;
            for (IWidget child : widget.getChildren()) {
                if (queue.size() + seen.size() >= MAX_NODES) {
                    truncated = true;
                    break;
                }
                if (child != null) queue.addLast(child);
            }
            String kind;
            if (widget instanceof ProgressWidget) {
                kind = "progress";
                progress++;
            } else if (widget instanceof ItemSlot || widget instanceof FluidSlot) {
                kind = widget instanceof ItemSlot ? "itemSlot" : "fluidSlot";
                slots++;
            } else if (widget instanceof ButtonWidget || widget instanceof AbstractCycleButtonWidget) {
                kind = "button";
                buttons++;
            } else continue;
            if (controls.size() == MAX_CONTROLS) {
                truncated = true;
                continue;
            }
            JsonObject row = rectangle(widget.getArea());
            row.addProperty("kind", kind);
            if (widget instanceof ProgressWidget) {
                float value = ((ProgressWidget) widget).getCurrentProgress();
                if (Float.isFinite(value)) row.addProperty("value", value);
                else row.addProperty("unavailable", "NON_FINITE_PROGRESS");
            }
            controls.add(row);
        }
        out.addProperty("widgetCount", seen.size());
        out.addProperty("progressWidgets", progress);
        out.addProperty("slotWidgets", slots);
        out.addProperty("buttonWidgets", buttons);
        out.addProperty("truncated", truncated);
        out.add("controls", controls);
    }

    private static JsonObject rectangle(Area area) {
        JsonObject bounds = new JsonObject();
        bounds.addProperty("x", area.x);
        bounds.addProperty("y", area.y);
        bounds.addProperty("width", area.width);
        bounds.addProperty("height", area.height);
        return bounds;
    }
}
