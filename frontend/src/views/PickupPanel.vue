<template>
  <section class="pickup-panel">
    <header class="pickup-head">
      <div>
        <h3 v-if="mode === 'photo'">原片交付与取件授权</h3>
        <h3 v-else-if="mode === 'output'">稿件素材核验</h3>
        <h3 v-else>发表佐证回查</h3>
        <p class="pickup-desc">
          <template v-if="mode === 'photo'">
            按原片关闭授权后，合作方新发起的领取不能再取得该片；已完成的历史领取凭据仍可回查。
          </template>
          <template v-else-if="mode === 'output'">
            只把本稿实际收到的取件计入发表佐证，未交付的片号不会被记成已领取。
          </template>
          <template v-else>
            回查发表实际受理的取件号、片号与授权用途。
          </template>
        </p>
      </div>
      <button class="btn ghost" type="button" :disabled="loading" @click="reload">刷新</button>
    </header>

    <p v-if="mode === 'output'" class="output-picker">
      <label>
        <span>核对稿件</span>
        <select v-model="selectedOutput" data-testid="pickup-output-select" @change="reload">
          <option v-for="row in outputRows" :key="row.id" :value="String(row.id)">
            #{{ row.id }} {{ row['成果标题'] }}
          </option>
        </select>
      </label>
    </p>

    <div v-if="loading" class="pickup-loading">正在读取交付状态…</div>
    <p v-else-if="errorMessage" class="error-text">{{ errorMessage }}</p>

    <div v-else class="pickup-list">
      <article v-for="photo in photos" :key="photo.片号" class="pickup-card"
               :data-testid="`delivery-${photo.片号}`" :data-delivered="photo.实际交付 ? 'yes' : 'no'">
        <div class="pickup-card-head">
          <strong>片号 {{ photo.片号 }}</strong>
          <span class="delivery-badge" :class="photo.实际交付 ? 'delivered' : 'pending'">
            {{ photo.交付状态 }}
          </span>
        </div>
        <p class="pickup-subject">{{ photo.拍摄对象 || '—' }}</p>
        <p class="pickup-line">
          取件号：<span v-if="photo.取件号.length">{{ photo.取件号.join('、') }}</span>
          <span v-else class="muted">尚未送出</span>
        </p>
        <div class="grant-list">
          <div v-for="grant in photo.授权" :key="grant.授权编号" class="grant-row">
            <span class="grant-no">{{ grant.授权编号 }}</span>
            <span class="grant-state" :class="grant.状态 === '有效' ? 'grant-active' : 'grant-revoked'">{{ grant.状态 }}</span>
            <span class="grant-use">{{ grant.授权用途 }}（稿件#{{ grant.关联稿件 }}）</span>
            <span v-if="grant.取件.length" class="grant-pickups">
              已领取：{{ grant.取件.map((p) => p.取件号).join('、') }}
            </span>
            <button
              v-if="grant.状态 === '有效'"
              class="link action-warn"
              type="button"
              :data-testid="`close-grant-${grant.授权编号}`"
              @click="closeGrant(photo.片号, grant.授权编号)"
            >关闭授权</button>
          </div>
          <p v-if="!photo.授权.length" class="muted">暂无取件授权</p>
        </div>

        <form class="claim-form" @submit.prevent="claim(photo.片号)">
          <input v-model="claimGrant[photo.片号]" :data-testid="`claim-grant-${photo.片号}`" placeholder="授权编号" />
          <input v-model="claimPerson[photo.片号]" :data-testid="`claim-person-${photo.片号}`" placeholder="领取人/合作方" />
          <button class="btn primary" type="submit" :data-testid="`claim-${photo.片号}`">登记领取</button>
        </form>
        <p v-if="feedback[photo.片号]" class="claim-feedback" :class="{ 'error-text': feedbackError[photo.片号] }">
          {{ feedback[photo.片号] }}
        </p>
      </article>
      <p v-if="!photos.length" class="empty-state">暂无可核对的影像</p>
    </div>

    <div v-if="mode === 'output' && readback.length" class="readback">
      <h4>发表后回查</h4>
      <table class="data-table">
        <thead><tr><th>取件号</th><th>片号</th><th>授权用途</th><th>领取人</th></tr></thead>
        <tbody>
          <tr v-for="item in readback" :key="item.取件号">
            <td>{{ item.取件号 }}</td>
            <td>{{ item.片号 }}</td>
            <td>{{ item.授权用途 }}</td>
            <td>{{ item.领取人 }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div v-if="mode === 'evidence'" class="readback">
      <table class="data-table" data-testid="evidence-table">
        <thead><tr><th>稿件编号</th><th>片号</th><th>取件号</th><th>授权用途</th><th>领取人</th></tr></thead>
        <tbody>
          <tr v-for="row in rows" :key="String(row.id)">
            <td>{{ row['稿件编号'] }}</td>
            <td>{{ row['片号'] }}</td>
            <td>{{ row['取件号'] }}</td>
            <td>{{ row['授权用途'] }}</td>
            <td>{{ row['领取人'] }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!rows.length" class="empty-state">尚未登记发表佐证</p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'

import {
  claimPhoto,
  closePhotoGrant,
  loadOutputDelivery,
  loadPhotoDelivery,
} from '@/api/backend-service'
import type { DeliveryPhoto, EntryRow } from '@/data/types'

const props = defineProps<{
  mode: 'photo' | 'output' | 'grant' | 'evidence'
  rows: EntryRow[]
}>()

const photos = ref<DeliveryPhoto[]>([])
const loading = ref(false)
const errorMessage = ref('')
const outputRows = ref<EntryRow[]>([])
const selectedOutput = ref('')
const readback = ref<{ 取件号: string; 片号: string; 授权用途: string; 领取人: string }[]>([])
const claimGrant = reactive<Record<string, string>>({})
const claimPerson = reactive<Record<string, string>>({})
const feedback = reactive<Record<string, string>>({})
const feedbackError = reactive<Record<string, boolean>>({})

function photoIds(): string[] {
  if (props.mode === 'photo') return props.rows.map((row) => String(row.id))
  return photos.value.map((photo) => photo.片号)
}

async function reload() {
  loading.value = true
  errorMessage.value = ''
  try {
    if (props.mode === 'photo') {
      outputRows.value = []
      const results = await Promise.all(props.rows.map((row) => loadPhotoDelivery(row.id)))
      photos.value = results.map((result) => ({
        片号: String(result.片号),
        拍摄对象: result.拍摄对象,
        实际交付: Boolean(result.实际交付),
        交付状态: String(result.交付状态),
        取件号: result.取件号 ?? [],
        授权: result.授权 ?? [],
      }))
    } else if (props.mode === 'output') {
      outputRows.value = props.rows
      if (!selectedOutput.value && props.rows.length) {
        selectedOutput.value = String(props.rows[0].id)
      }
      if (!selectedOutput.value) {
        photos.value = []
        return
      }
      const result = await loadOutputDelivery(selectedOutput.value)
      photos.value = (result.片 ?? []).map((item) => ({
        ...item,
        取件号: item.取件号 ?? [],
        授权: item.授权 ?? [],
      }))
      readback.value = await loadReadback(selectedOutput.value)
    } else {
      photos.value = []
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '交付状态读取失败'
  } finally {
    loading.value = false
  }
}

async function loadReadback(outputId: string) {
  const response = await fetch(`/api/photo-pickup/output/${outputId}/evidence`)
  if (!response.ok) return []
  const data = await response.json()
  return (data.发表登记?.取件号 ?? []).map((no: string, index: number) => ({
    取件号: no,
    片号: data.发表登记?.片号?.[index] ?? '',
    授权用途: data.发表登记?.授权用途 ?? '',
    领取人: '',
  }))
}

async function claim(photoId: string) {
  feedback[photoId] = ''
  feedbackError[photoId] = false
  const grant = claimGrant[photoId] ?? ''
  const person = claimPerson[photoId] ?? ''
  const idempotencyKey = `${props.mode}-${selectedOutput.value}-${photoId}-${grant}-${person}`
  const result = await claimPhoto(photoId, {
    授权编号: grant,
    领取人: person,
    幂等键: idempotencyKey,
  })
  feedback[photoId] = result.message
  feedbackError[photoId] = !result.ok
  if (result.ok) await reload()
}

async function closeGrant(photoId: string, grantNo: string) {
  const result = await closePhotoGrant(photoId, grantNo)
  feedback[photoId] = result.message
  feedbackError[photoId] = !result.ok
  await reload()
}

onMounted(reload)
watch(() => props.rows, reload, { deep: true })
</script>

<style scoped>
.pickup-panel {
  margin: 16px 0;
  padding: 16px;
  background: #fff;
  border: 1px solid #cfdbd5;
  border-radius: 10px;
}
.pickup-head { display: flex; justify-content: space-between; align-items: flex-start; }
.pickup-head h3 { margin: 0 0 4px; font-size: 15px; }
.pickup-desc { margin: 0; color: #50665e; font-size: 12px; }
.pickup-loading { color: #94a3b8; padding: 12px 0; }
.output-picker label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: #50665e; max-width: 480px; margin: 12px 0; }
.pickup-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px; margin-top: 12px; }
.pickup-card { border: 1px solid #e2e8e3; border-radius: 8px; padding: 12px; }
.pickup-card-head { display: flex; justify-content: space-between; align-items: center; }
.delivery-badge { font-size: 12px; padding: 2px 8px; border-radius: 10px; }
.delivery-badge.delivered { background: #dcfce7; color: #166534; }
.delivery-badge.pending { background: #fef3c7; color: #92400e; }
.pickup-subject { margin: 4px 0; font-size: 12px; color: #50665e; }
.pickup-line { font-size: 12px; margin: 4px 0; }
.muted { color: #94a3b8; }
.grant-list { margin: 8px 0; border-top: 1px dashed #e2e8e3; padding-top: 8px; }
.grant-row { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12px; margin-bottom: 6px; }
.grant-no { font-weight: 600; color: #175849; }
.grant-state { padding: 1px 6px; border-radius: 8px; }
.grant-active { background: #dcfce7; color: #166534; }
.grant-revoked { background: #fee2e2; color: #991b1b; }
.grant-use { color: #50665e; }
.grant-pickups { color: #1f6feb; }
.claim-form { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
.claim-form input { flex: 1; min-width: 90px; border: 1px solid #cfdbd5; border-radius: 6px; padding: 5px 8px; font-size: 12px; }
.claim-feedback { font-size: 12px; margin: 6px 0 0; color: #166534; }
.readback { margin-top: 16px; }
</style>
