(function () {
  const STATUS_LABEL = {
    queued: "待排缸",
    dyeing: "染色中",
    dyed: "染毕",
    wound: "已络筒",
    finished: "成品",
    shipped: "已出库",
  };

  window.MasterDetailBench = {
    data() {
      return {
        lots: [],
        selectedId: null,
        detail: null,
        timeline: [],
        seatLeds: [],
        search: "",
        err: "",
        note: "",
        loading: false,
      };
    },
    computed: {
      filteredLots() {
        const q = this.search.trim().toLowerCase();
        if (!q) return this.lots;
        return this.lots.filter(
          (l) =>
            l.lot_code.toLowerCase().includes(q) ||
            (l.color_name && l.color_name.toLowerCase().includes(q))
        );
      },
    },
    methods: {
      statusText(s) {
        return STATUS_LABEL[s] || s;
      },
      async refreshList() {
        this.loading = true;
        this.err = "";
        try {
          const res = await YarnApi.listCones();
          this.lots = res.items || [];
          if (!this.selectedId && this.lots.length) {
            await this.selectLot(this.lots[0].id);
          }
        } catch (e) {
          this.err = e.message;
        } finally {
          this.loading = false;
        }
      },
      async selectLot(id) {
        this.selectedId = id;
        try {
          const [d, t, s] = await Promise.all([
            YarnApi.getCone(id),
            YarnApi.getTimeline(id),
            YarnApi.getSeatLeds(id),
          ]);
          this.detail = d;
          this.timeline = (t.events || []).slice().reverse();
          this.seatLeds = s.seats || [];
        } catch (e) {
          this.err = e.message;
        }
      },
      async clearPulses(seat) {
        this.err = "";
        this.note = "";
        try {
          await YarnApi.clearSeatPulses(this.selectedId, seat.side);
          this.note = seat.side + " 路空座脉冲已清零（不产生米数）";
          await this.selectLot(this.selectedId);
        } catch (e) {
          this.err = e.message;
        }
      },
      ledClass(seat) {
        if (seat.wound) return "badge";
        if (seat.led.indexOf("空座") >= 0 || seat.led.indexOf("未对位") >= 0 || seat.led.indexOf("悬空") >= 0)
          return "badge badge-danger";
        return "badge badge-warn";
      },
      moistureClass(pct) {
        return pct > 7.5 ? "badge badge-warn" : "badge";
      },
    },
    mounted() {
      this.refreshList();
    },
    template: `
      <div class="master-detail">
        <section class="panel">
          <div class="panel-head">纱批列表</div>
          <div style="padding:10px 12px;border-bottom:1px solid var(--cream-200)">
            <input v-model="search" placeholder="批号 / 色号" style="width:100%;padding:8px;border-radius:8px;border:1px solid var(--cream-200)" />
          </div>
          <ul class="lot-list">
            <li v-for="lot in filteredLots" :key="lot.id"
                :class="{ selected: lot.id === selectedId }"
                @click="selectLot(lot.id)">
              <div class="lot-code">{{ lot.lot_code }}</div>
              <div class="lot-meta">{{ lot.color_name }} · {{ statusText(lot.status) }}</div>
            </li>
          </ul>
        </section>
        <section class="panel" v-if="detail">
          <div class="panel-head">批详情与染程时间线</div>
          <div class="detail-grid">
            <div class="detail-card">
              <h3>{{ detail.lot.lot_code }} — {{ detail.lot.color_name }}</h3>
              <div class="kv">
                <span class="k">混纺</span><span>{{ detail.lot.fiber_blend }}</span>
                <span class="k">状态</span><span>{{ statusText(detail.lot.status) }}</span>
                <span class="k">目标捻度</span><span>{{ detail.lot.target_twist_cpm }} cpm</span>
                <span class="k">含水</span>
                <span><span :class="moistureClass(detail.lot.moisture_pct)">{{ detail.lot.moisture_pct }}%</span></span>
                <span class="k">染缸</span><span>{{ detail.lot.vat_code || '—' }}</span>
                <span class="k">络筒闸门</span>
                <span>{{ detail.winding_gate.allowed ? '可上络筒' : detail.winding_gate.reason }}</span>
              </div>
              <div class="panel-head" style="border-radius:8px 8px 0 0;margin-top:8px">米数灯 · 筒管对位</div>
              <div class="kv" style="margin-top:10px" v-for="seat in seatLeds" :key="seat.side">
                <span class="k">{{ seat.side === 'left' ? '左路' : '右路' }}</span>
                <span>
                  <span :class="ledClass(seat)">{{ seat.led }}</span>
                  <span class="lot-meta" v-if="seat.barcode"> · {{ seat.barcode }}</span>
                  <span class="lot-meta" v-if="seat.empty_pulse_count"> · 空座脉冲 {{ seat.empty_pulse_count }}</span>
                </span>
              </div>
              <div v-if="seatLeds.some(s => s.led.indexOf('空座') >= 0 || s.led.indexOf('未对位') >= 0)" style="display:flex;gap:8px;flex-wrap:wrap">
                <button class="btn" style="background:var(--cream-200)" v-for="seat in seatLeds.filter(s => s.led.indexOf('空座') >= 0)" :key="'clear-'+seat.side" @click="clearPulses(seat)">换班清零 {{ seat.side }} 路脉冲</button>
              </div>
              <p style="color:var(--ok);font-size:0.85rem" v-if="note">{{ note }}</p>
              <p class="err" v-if="err">{{ err }}</p>
            </div>
            <div>
              <div class="panel-head" style="border-radius:8px 8px 0 0">垂直时间线</div>
              <ol class="timeline" style="padding:16px 16px 16px 32px;max-height:420px;overflow:auto">
                <li v-for="ev in timeline" :key="ev.id">
                  <div class="time">{{ ev.occurred_at }}</div>
                  <div class="title">{{ ev.title }}</div>
                  <div>{{ ev.detail }}</div>
                  <div class="lot-meta">{{ ev.event_kind }} · {{ ev.actor }}</div>
                </li>
              </ol>
            </div>
          </div>
        </section>
        <section class="panel" v-else>
          <div class="panel-head">请选择左侧纱批</div>
        </section>
      </div>
    `,
  };
})();