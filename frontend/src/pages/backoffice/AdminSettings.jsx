import React, { useEffect, useState } from 'react';
import { api } from '../../lib/api';
import { Button } from '../../components/ui/Button';
import { Input } from '../../components/ui/Input';
import {
  Save,
  Settings as SettingsIcon,
  Loader2,
  Percent,
  Award,
  Wallet,
  Building2,
  MessageCircle,
  FileSignature,
  ShieldCheck,
  Copy,
  Clock
} from 'lucide-react';
import { toast } from 'sonner';

export default function AdminSettings() {
  const [settings, setSettings] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testingD4Sign, setTestingD4Sign] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const s = await api.get('/api/admin/settings');
      setSettings(s);
    } finally { setLoading(false); }
  };
  useEffect(() => { load(); }, []);

  const save = async () => {
    setSaving(true);
    try {
      const payload = {
        affiliate_commission_rate: parseFloat(settings.affiliate_commission_rate),
        network1_generations: (settings.network1_generations || []).map(x => parseFloat(x) || 0),
        network2_generations: (settings.network2_generations || []).map(x => parseFloat(x) || 0),
        propaganda_threshold_referrals: parseInt(settings.propaganda_threshold_referrals, 10) || 0,
        propaganda_threshold_period_days: parseInt(settings.propaganda_threshold_period_days, 10) || 30,
        withdrawal_enabled: !!settings.withdrawal_enabled,
        withdrawal_min_amount: parseFloat(settings.withdrawal_min_amount) || 0,
        withdrawal_release_days: parseInt(settings.withdrawal_release_days, 10) || 0,
        company_name: settings.company_name || '',
        company_cnpj: settings.company_cnpj || '',
        company_address: settings.company_address || '',
        company_city: settings.company_city || '',
        company_state: settings.company_state || '',
        company_zip: settings.company_zip || '',
        company_phone: settings.company_phone || '',
        company_email: settings.company_email || '',
        invoice_prefix: settings.invoice_prefix || 'OXX',
        // Iter 61: WhatsApp de vendas
        whatsapp_enabled: !!settings.whatsapp_enabled,
        whatsapp_number: (settings.whatsapp_number || '').replace(/\D/g, ''),
        whatsapp_message_template: settings.whatsapp_message_template || '',
        payroll_terms_text: settings.payroll_terms_text || '',
        // D4Sign Integração de Contratos
        d4sign_token_api: settings.d4sign_token_api || '',
        d4sign_crypt_key: settings.d4sign_crypt_key || '',
        d4sign_safe_uuid: settings.d4sign_safe_uuid || '',
        d4sign_folder_uuid: settings.d4sign_folder_uuid || '',
        d4sign_environment: settings.d4sign_environment || 'production',
        d4sign_oxx_signer_name: settings.d4sign_oxx_signer_name || 'Oxx Pharma Magistral Ltda',
        d4sign_oxx_signer_email: settings.d4sign_oxx_signer_email || 'convenio@oxxpharma.com',
        // Baixa automática de pedidos pendentes
        pending_order_auto_writeoff_enabled: !!settings.pending_order_auto_writeoff_enabled,
        pending_order_auto_writeoff_value: Math.max(1, parseInt(settings.pending_order_auto_writeoff_value, 10) || 72),
        pending_order_auto_writeoff_unit: settings.pending_order_auto_writeoff_unit === 'days' ? 'days' : 'hours',
      };
      const updated = await api.put('/api/admin/settings', payload);
      setSettings(updated);
      toast.success('Configurações salvas com sucesso');
    } catch (err) { toast.error(err.message); } finally { setSaving(false); }
  };

  const handleTestD4Sign = async () => {
    setTestingD4Sign(true);
    try {
      const res = await api.get('/api/admin/d4sign/test-connection');
      if (res?.ok) {
        toast.success(res.message || 'Conexão com D4Sign bem sucedida!');
      } else {
        toast.error(res?.message || 'Falha ao conectar com D4Sign.');
      }
    } catch (err) {
      toast.error(err.message || 'Erro ao testar conexão com D4Sign');
    } finally {
      setTestingD4Sign(false);
    }
  };

  const updateGen = (key, idx, val) => {
    const arr = [...(settings[key] || [0, 0, 0, 0, 0, 0])];
    arr[idx] = val;
    setSettings({ ...settings, [key]: arr });
  };

  if (loading || !settings) return <div className="p-10 text-center"><Loader2 className="w-8 h-8 animate-spin inline text-brand-main" /></div>;

  return (
    <div data-testid="admin-settings">
      <div className="flex items-center justify-between flex-wrap gap-3 mb-6">
        <div>
          <h1 className="font-heading font-black text-3xl text-txt-primary flex items-center gap-3"><SettingsIcon className="w-7 h-7 text-brand-main" /> Configurações</h1>
          <p className="text-sm text-txt-secondary mt-1">Cashbacks, promoção a Propagandista e saques.</p>
        </div>
        <Button onClick={save} loading={saving} data-testid="save-settings"><Save className="w-4 h-4" /> Salvar</Button>
      </div>

      <div className="grid lg:grid-cols-2 gap-6">
        {/* Afiliado */}
        <div className="bg-white rounded-xl border border-border p-6">
          <h2 className="font-heading font-black text-lg flex items-center gap-2 mb-4"><Percent className="w-5 h-5 text-brand-main" /> Cashback de Indicação (link)</h2>
          <Input
            label="Taxa sobre subtotal (ex: 0.08 = 8%)"
            type="number" step="0.001"
            value={settings.affiliate_commission_rate}
            onChange={e => setSettings({ ...settings, affiliate_commission_rate: e.target.value })}
            hint="Pago ao sponsor direto em TODA compra, independente da rede."
            data-testid="affiliate-rate"
          />
        </div>

        {/* Promoção a Propagandista */}
        <div className="bg-white rounded-xl border border-border p-6">
          <h2 className="font-heading font-black text-lg flex items-center gap-2 mb-4"><Award className="w-5 h-5 text-brand-main" /> Critério de promoção a Propagandista</h2>
          <div className="grid grid-cols-2 gap-3">
            <Input label="Mínimo de indicações" type="number" value={settings.propaganda_threshold_referrals} onChange={e => setSettings({ ...settings, propaganda_threshold_referrals: e.target.value })} data-testid="threshold-referrals" />
            <Input label="Período (dias)" type="number" value={settings.propaganda_threshold_period_days} onChange={e => setSettings({ ...settings, propaganda_threshold_period_days: e.target.value })} data-testid="threshold-days" />
          </div>
          <p className="text-xs text-txt-secondary mt-2">
            Clientes com ≥ {settings.propaganda_threshold_referrals} indicações nos últimos {settings.propaganda_threshold_period_days} dias aparecerão como candidatos.
          </p>
        </div>
      </div>

      {/* Equipe 1 & 2 */}
      <div className="grid lg:grid-cols-2 gap-6 mt-6">
        <div className="bg-white rounded-xl border border-border p-6">
          <h2 className="font-heading font-black text-lg mb-1">Equipe 1 — Corporativa (importada)</h2>
          <p className="text-xs text-txt-secondary mb-4">Percentuais sobre subtotal da venda, por geração.</p>
          <div className="grid grid-cols-2 gap-3">
            {[0, 1, 2, 3, 4, 5].map(i => (
              <Input
                key={`n1-${i}`}
                label={`${i + 1}ª geração (%)`}
                type="number" step="0.01"
                value={settings.network1_generations?.[i] ?? 0}
                onChange={e => updateGen('network1_generations', i, e.target.value)}
                data-testid={`n1-gen-${i + 1}`}
              />
            ))}
          </div>
        </div>
        <div className="bg-white rounded-xl border border-border p-6">
          <h2 className="font-heading font-black text-lg mb-1">Equipe 2 — Propagandistas</h2>
          <p className="text-xs text-txt-secondary mb-4">Percentuais para usuários promovidos organicamente.</p>
          <div className="grid grid-cols-2 gap-3">
            {[0, 1, 2, 3, 4, 5].map(i => (
              <Input
                key={`n2-${i}`}
                label={`${i + 1}ª geração (%)`}
                type="number" step="0.01"
                value={settings.network2_generations?.[i] ?? 0}
                onChange={e => updateGen('network2_generations', i, e.target.value)}
                data-testid={`n2-gen-${i + 1}`}
              />
            ))}
          </div>
        </div>
      </div>

      {/* Saques */}
      <div className="bg-white rounded-xl border border-border p-6 mt-6">
        <h2 className="font-heading font-black text-lg flex items-center gap-2 mb-4"><Wallet className="w-5 h-5 text-brand-main" /> Saques (PIX)</h2>
        <label className="flex items-center gap-2 text-sm mb-4">
          <input type="checkbox" checked={!!settings.withdrawal_enabled} onChange={e => setSettings({ ...settings, withdrawal_enabled: e.target.checked })} data-testid="withdrawal-enabled" />
          <span className="font-semibold">Ativar saques</span>
          <span className="text-xs text-txt-secondary">(quando ativo, usuários podem solicitar saque via PIX)</span>
        </label>
        <div className="grid md:grid-cols-2 gap-3">
          <Input label="Valor mínimo de saque (R$)" type="number" step="0.01" value={settings.withdrawal_min_amount} onChange={e => setSettings({ ...settings, withdrawal_min_amount: e.target.value })} />
          <Input label="Dias para liberação após pagamento" type="number" value={settings.withdrawal_release_days} onChange={e => setSettings({ ...settings, withdrawal_release_days: e.target.value })} hint="Tempo de quarentena antes da cashback liberar para saque" />
        </div>
      </div>

      {/* Baixa automática de pedidos com pagamento pendente */}
      <div className="bg-white rounded-xl border border-border p-6 mt-6" data-testid="pending-writeoff-settings">
        <h2 className="font-heading font-black text-lg flex items-center gap-2 mb-1">
          <Clock className="w-5 h-5 text-amber-600" /> Baixa automática de pedidos pendentes
        </h2>
        <p className="text-xs text-txt-secondary mb-4">
          Pedidos que permanecerem com pagamento pendente por mais tempo que o configurado abaixo receberão baixa automaticamente, saindo da lista principal de pedidos para a aba <strong>Pedidos Baixados</strong> (com estorno automático de estoque, cashback, voucher e cupom).
        </p>
        <label className="flex items-center gap-2 text-sm mb-4 cursor-pointer">
          <input
            type="checkbox"
            checked={!!settings.pending_order_auto_writeoff_enabled}
            onChange={e => setSettings({ ...settings, pending_order_auto_writeoff_enabled: e.target.checked })}
            data-testid="pending-writeoff-enabled"
          />
          <span className="font-semibold">Ativar baixa automática de pedidos pendentes</span>
          <span className="text-xs text-txt-secondary">(verificação executada automaticamente a cada 15 minutos)</span>
        </label>
        <div className="grid md:grid-cols-2 gap-3 max-w-xl">
          <Input
            label="Tempo máximo em pagamento pendente"
            type="number"
            min="1"
            step="1"
            value={settings.pending_order_auto_writeoff_value ?? 72}
            onChange={e => setSettings({ ...settings, pending_order_auto_writeoff_value: e.target.value })}
            data-testid="pending-writeoff-value"
          />
          <div>
            <label className="text-sm font-bold text-txt-secondary block mb-1">Unidade de tempo</label>
            <select
              value={settings.pending_order_auto_writeoff_unit || 'hours'}
              onChange={e => setSettings({ ...settings, pending_order_auto_writeoff_unit: e.target.value })}
              className="w-full h-10 px-3 border border-border rounded-lg text-sm bg-white"
              data-testid="pending-writeoff-unit"
            >
              <option value="hours">Horas</option>
              <option value="days">Dias</option>
            </select>
          </div>
        </div>
        <div className="flex flex-wrap gap-1.5 mt-3">
          {[
            { label: '24 horas', v: 24, u: 'hours' },
            { label: '48 horas', v: 48, u: 'hours' },
            { label: '3 dias', v: 3, u: 'days' },
            { label: '7 dias', v: 7, u: 'days' },
            { label: '15 dias', v: 15, u: 'days' },
            { label: '30 dias', v: 30, u: 'days' },
          ].map(p => (
            <button
              key={p.label}
              type="button"
              onClick={() => setSettings({ ...settings, pending_order_auto_writeoff_value: p.v, pending_order_auto_writeoff_unit: p.u })}
              className="text-xs px-2.5 py-1 rounded-lg border border-border bg-bg-secondary hover:bg-amber-50 hover:border-amber-300 text-txt-primary font-medium transition"
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {/* Empresa (para nota de faturamento) */}
      <div className="bg-white rounded-xl border border-border p-6 mt-6">
        <h2 className="font-heading font-black text-lg flex items-center gap-2 mb-1"><Building2 className="w-5 h-5 text-brand-main" /> Dados da empresa</h2>
        <p className="text-xs text-txt-secondary mb-4">Aparecem no cabeçalho das notas de faturamento.</p>
        <div className="grid md:grid-cols-2 gap-3">
          <Input label="Razão social" value={settings.company_name || ''} onChange={e => setSettings({ ...settings, company_name: e.target.value })} data-testid="company-name" />
          <Input label="CNPJ" value={settings.company_cnpj || ''} onChange={e => setSettings({ ...settings, company_cnpj: e.target.value })} placeholder="00.000.000/0000-00" />
          <Input label="Endereço" className="md:col-span-2" value={settings.company_address || ''} onChange={e => setSettings({ ...settings, company_address: e.target.value })} />
          <Input label="Cidade" value={settings.company_city || ''} onChange={e => setSettings({ ...settings, company_city: e.target.value })} />
          <div className="grid grid-cols-2 gap-3">
            <Input label="UF" value={settings.company_state || ''} onChange={e => setSettings({ ...settings, company_state: e.target.value })} maxLength={2} />
            <Input label="CEP" value={settings.company_zip || ''} onChange={e => setSettings({ ...settings, company_zip: e.target.value })} />
          </div>
          <Input label="Telefone" value={settings.company_phone || ''} onChange={e => setSettings({ ...settings, company_phone: e.target.value })} />
          <Input label="Email" value={settings.company_email || ''} onChange={e => setSettings({ ...settings, company_email: e.target.value })} />
          <Input label="Prefixo do nº da nota" className="md:col-span-2" value={settings.invoice_prefix || ''} onChange={e => setSettings({ ...settings, invoice_prefix: e.target.value })} hint={`Exemplo atual: ${settings.invoice_prefix || 'OXX'}-000001`} />
        </div>
      </div>

      {/* Iter 61: WhatsApp de vendas */}
      <div className="bg-white rounded-xl border border-border p-6 mt-6" data-testid="whatsapp-settings">
        <h2 className="font-heading font-black text-lg flex items-center gap-2 mb-1"><MessageCircle className="w-5 h-5 text-[#25D366]" /> Botão "Comprar pelo WhatsApp"</h2>
        <p className="text-xs text-txt-secondary mb-4">Se ativo, aparece um botão verde na página de cada produto que abre uma conversa no WhatsApp já com a mensagem preenchida.</p>
        <label className="flex items-center gap-2 text-sm mb-4">
          <input type="checkbox" checked={!!settings.whatsapp_enabled} onChange={e => setSettings({ ...settings, whatsapp_enabled: e.target.checked })} data-testid="whatsapp-enabled" />
          <span className="font-semibold">Ativar botão nos produtos</span>
        </label>
        <div className="grid md:grid-cols-2 gap-3">
          <Input label="Número do WhatsApp (com DDI, só dígitos)" value={settings.whatsapp_number || ''} onChange={e => setSettings({ ...settings, whatsapp_number: e.target.value })} placeholder="Ex: 5511999998888" data-testid="whatsapp-number" hint="Formato E.164 sem sinal. Ex: 55 + DDD + número." />
        </div>
        <div className="mt-3">
          <label className="text-sm font-bold text-txt-secondary block mb-1">Template da mensagem</label>
          <textarea
            rows={4}
            value={settings.whatsapp_message_template || ''}
            onChange={e => setSettings({ ...settings, whatsapp_message_template: e.target.value })}
            className="w-full px-3 py-2 border border-border rounded-lg text-sm font-mono"
            placeholder="Olá! Tenho interesse no produto *{product_name}* — R$ {product_price}. Link: {product_url}"
            data-testid="whatsapp-template"
          />
          <p className="text-xs text-txt-secondary mt-1">Variáveis disponíveis: <code>{'{product_name}'}</code>, <code>{'{product_price}'}</code>, <code>{'{product_url}'}</code>, <code>{'{quantity}'}</code></p>
        </div>
      </div>

      {/* Convênio: Termo de Adesão e Autorização de Desconto em Folha */}
      <div className="bg-white rounded-xl border border-border p-6 mt-6" data-testid="payroll-terms-settings">
        <h2 className="font-heading font-black text-lg flex items-center gap-2 mb-1">
          📜 Termo de Adesão e Autorização de Desconto em Folha (Convênio)
        </h2>
        <p className="text-xs text-txt-secondary mb-4">
          Este texto é exibido em uma caixa rolável no checkout do funcionário ao selecionar "Desconto em folha".
          No momento do aceite, os marcadores <code>@variável</code> são substituídos pelos dados reais do funcionário e do pedido.
        </p>

        {/* Chips de Variáveis */}
        <div className="mb-3">
          <label className="text-xs font-bold text-txt-primary block mb-1.5">
            Clique em uma variável para copiar ou inserir no texto do termo:
          </label>
          <div className="flex flex-wrap gap-1.5">
            {[
              { code: '@nomecompleto', label: 'Nome do Funcionário' },
              { code: '@cpf', label: 'CPF' },
              { code: '@matricula', label: 'Matrícula Funcional' },
              { code: '@empresa', label: 'Empresa Credenciada' },
              { code: '@cnpj', label: 'CNPJ Empresa' },
              { code: '@valor', label: 'Valor do Pedido' },
              { code: '@parcelas', label: 'Parcelamento' },
              { code: '@datahora', label: 'Data e Hora' },
            ].map(varChip => (
              <button
                key={varChip.code}
                type="button"
                onClick={() => {
                  const current = settings.payroll_terms_text || '';
                  setSettings({ ...settings, payroll_terms_text: current + ' ' + varChip.code });
                  toast.info(`Variável ${varChip.code} adicionada ao texto!`);
                }}
                className="text-xs bg-slate-100 hover:bg-brand-light hover:text-brand-main text-slate-800 font-mono font-semibold px-2.5 py-1 rounded-lg border border-slate-300 transition flex items-center gap-1"
                title={`Inserir ${varChip.code} (${varChip.label})`}
              >
                <span>{varChip.code}</span>
                <span className="text-[10px] text-slate-500 font-normal font-sans">({varChip.label})</span>
              </button>
            ))}
          </div>
        </div>

        <textarea
          rows={12}
          value={settings.payroll_terms_text || ''}
          onChange={e => setSettings({ ...settings, payroll_terms_text: e.target.value })}
          className="w-full px-3 py-2.5 border border-border rounded-lg text-xs font-mono leading-relaxed bg-slate-50 shadow-inner focus:bg-white focus:ring-2 focus:ring-brand-main"
          placeholder="ANEXO I - TERMO DE ADESÃO E AUTORIZAÇÃO DE DESCONTO..."
          data-testid="payroll-terms-template-editor"
        />
        <div className="flex justify-between items-center mt-2 text-xs text-txt-secondary">
          <span>Campos entre <code>@...</code> ou <code>{'{...}'}</code> serão preenchidos dinamicamente pelo sistema.</span>
          <button
            type="button"
            onClick={() => {
              if (window.confirm('Restaurar o modelo padrão do Termo de Adesão da OxxPharma?')) {
                setSettings({
                  ...settings,
                  payroll_terms_text: `ANEXO I - TERMO DE ADESÃO E AUTORIZAÇÃO DE DESCONTO\n\nPelo presente instrumento, eu, @nomecompleto, inscrito(a) no CPF sob nº @cpf, matrícula funcional nº @matricula, empregado(a) da @empresa (CNPJ nº @cnpj), doravante denominada CONVENIADA, declaro, para todos os fins de direito, que, de forma livre, voluntária, expressa, prévia e inequívoca, manifesto minha adesão ao Convênio Comercial celebrado entre a CONVENIADA e a OXX PHARMA MAGISTRAL LTDA., CNPJ nº 03.446.178/0001-59, doravante denominada OXX PHARMA, tendo por objeto a disponibilização de condições comerciais diferenciadas para aquisição de produtos, nos termos do instrumento principal.\n\nDeclaro que conheço e compreendo as condições do Convênio Comercial, bem como as condições comerciais aplicáveis às aquisições realizadas junto à OXX PHARMA, estando ciente de que minha adesão é facultativa e não constitui condição para minha admissão, permanência, promoção ou progressão profissional, inexistindo qualquer obrigação de aquisição de produtos.\n\nEm caráter individual e específico, AUTORIZO EXPRESSAMENTE a CONVENIADA a efetuar, em minha folha de pagamento, os descontos correspondentes aos valores por mim efetivamente devidos em razão das aquisições realizadas no âmbito do referido Convênio (no valor total de @valor em @parcelas), observados os valores informados pela OXX PHARMA, os limites legais, regulamentares e convencionais aplicáveis e a efetiva disponibilidade para processamento em folha.\n\nA presente autorização restringe-se aos valores decorrentes de aquisições realizadas por mim no âmbito do Convênio Comercial, não abrangendo quaisquer obrigações estranhas à relação comercial estabelecida com a OXX PHARMA. Eventual impossibilidade de desconto integral, por qualquer motivo, não implicará autorização para descontos superiores aos legalmente permitidos, devendo eventual saldo remanescente ser tratado diretamente entre as partes interessadas.\n\nA presente autorização permanecerá válida enquanto perdurar minha participação no Convênio, podendo ser revogada mediante comunicação escrita à CONVENIADA, produzindo efeitos para as obrigações futuras após a efetiva ciência da revogação, sem prejuízo dos valores regularmente constituídos anteriormente à sua efetivação.\n\nDeclaro estar ciente de que os dados necessários à operacionalização das aquisições e dos respectivos descontos poderão ser tratados e compartilhados entre a CONVENIADA e a OXX PHARMA, exclusivamente para as finalidades relacionadas ao Convênio, observada a legislação aplicável de proteção de dados pessoais.\n\nPor fim, declaro que li integralmente o presente Termo, que tive ciência de seu conteúdo e que minha adesão e autorização são prestadas de forma livre e consciente, sem qualquer vício de consentimento.\n\nMaringá, @datahora.`
                });
                toast.success('Modelo padrão do termo restaurado!');
              }
            }}
            className="text-brand-main font-semibold hover:underline"
          >
            Restaurar modelo padrão
          </button>
        </div>
      </div>

      {/* Integração D4Sign - Contratos de Convênio */}
      <div className="bg-white rounded-xl border border-border p-6 mt-6" data-testid="d4sign-settings">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
          <div>
            <h2 className="font-heading font-black text-lg flex items-center gap-2">
              <FileSignature className="w-5 h-5 text-brand-main" /> Integração D4Sign (Assinatura de Contratos)
            </h2>
            <p className="text-xs text-txt-secondary mt-0.5">
              Configurações para envio automático e sincronização de contratos de empresas conveniadas via API do D4Sign.
            </p>
          </div>
          <button
            type="button"
            onClick={handleTestD4Sign}
            disabled={testingD4Sign}
            className="inline-flex items-center gap-2 px-3 py-1.5 text-xs font-semibold rounded-lg border border-border bg-slate-50 text-txt-primary hover:bg-slate-100 transition shadow-sm disabled:opacity-60 shrink-0"
          >
            {testingD4Sign ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ShieldCheck className="w-3.5 h-3.5 text-brand-main" />}
            {testingD4Sign ? 'Testando...' : 'Testar Conexão D4Sign'}
          </button>
        </div>

        <div className="grid md:grid-cols-2 gap-4">
          <Input
            label="Token API D4Sign"
            type="password"
            value={settings.d4sign_token_api || ''}
            onChange={e => setSettings({ ...settings, d4sign_token_api: e.target.value })}
            placeholder="live_token_... ou demo_token_..."
            hint="Chave obtida no painel D4Sign > Integração / API"
          />

          <Input
            label="Crypt Key D4Sign"
            type="password"
            value={settings.d4sign_crypt_key || ''}
            onChange={e => setSettings({ ...settings, d4sign_crypt_key: e.target.value })}
            placeholder="live_crypt_... ou demo_crypt_..."
            hint="Chave de criptografia fornecida pelo D4Sign"
          />

          <Input
            label="Safe UUID (Cofre D4Sign)"
            value={settings.d4sign_safe_uuid || ''}
            onChange={e => setSettings({ ...settings, d4sign_safe_uuid: e.target.value })}
            placeholder="Ex: 550e8400-e29b-41d4-a716-446655440000"
            hint="UUID do cofre onde os documentos de convênio serão salvos"
          />

          <Input
            label="Folder UUID (Pasta opcional)"
            value={settings.d4sign_folder_uuid || ''}
            onChange={e => setSettings({ ...settings, d4sign_folder_uuid: e.target.value })}
            placeholder="Opcional: UUID da subpasta no cofre"
            hint="Deixe em branco para armazenar na raiz do cofre"
          />

          <div>
            <label className="block text-xs font-semibold text-txt-primary mb-1">
              Ambiente D4Sign
            </label>
            <select
              value={settings.d4sign_environment || 'production'}
              onChange={e => setSettings({ ...settings, d4sign_environment: e.target.value })}
              className="w-full px-3 py-2 border border-border rounded-lg text-sm bg-white focus:ring-2 focus:ring-brand-main"
            >
              <option value="production">Produção (secure.d4sign.com.br)</option>
              <option value="sandbox">Sandbox / Homologação (sandbox.d4sign.com.br)</option>
            </select>
            <p className="text-[11px] text-txt-secondary mt-1">
              Em produção, contratos assinados geram validade jurídica real.
            </p>
          </div>

          <Input
            label="Nome do Signatário da OxxPharma"
            value={settings.d4sign_oxx_signer_name || ''}
            onChange={e => setSettings({ ...settings, d4sign_oxx_signer_name: e.target.value })}
            placeholder="Oxx Pharma Magistral Ltda"
            hint="Nome que constará na assinatura da OxxPharma"
          />

          <Input
            label="Email do Signatário da OxxPharma"
            value={settings.d4sign_oxx_signer_email || ''}
            onChange={e => setSettings({ ...settings, d4sign_oxx_signer_email: e.target.value })}
            placeholder="convenio@oxxpharma.com"
            hint="Email que recebe as notificações e via do contrato assinado"
          />

          <div className="p-3 bg-slate-50 border border-border rounded-lg text-xs">
            <span className="font-semibold text-txt-primary block mb-1">URL de Retorno / Webhook D4Sign</span>
            <div className="flex items-center gap-2">
              <code className="bg-white border px-2 py-1 rounded text-[11px] text-slate-800 break-all select-all flex-1">
                {typeof window !== 'undefined' ? `${window.location.origin}/api/webhooks/d4sign` : '/api/webhooks/d4sign'}
              </code>
              <button
                type="button"
                onClick={() => {
                  if (typeof navigator !== 'undefined' && navigator.clipboard) {
                    navigator.clipboard.writeText(`${window.location.origin}/api/webhooks/d4sign`);
                    toast.success('URL do webhook copiada!');
                  }
                }}
                className="p-1.5 bg-white border rounded hover:bg-slate-50 text-slate-700"
                title="Copiar URL do Webhook"
              >
                <Copy className="w-3.5 h-3.5" />
              </button>
            </div>
            <p className="text-[11px] text-txt-secondary mt-1">
              Cadastre esta URL no D4Sign para sincronização instantânea quando o cliente assinar.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
