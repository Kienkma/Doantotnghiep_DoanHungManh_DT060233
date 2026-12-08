package com.example.anti_fakecall

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.Switch
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView

class BlockRuleAdapter(
    private val onToggle: (BlockRule, Boolean) -> Unit,
    private val onDelete: (BlockRule) -> Unit
) : RecyclerView.Adapter<BlockRuleAdapter.Holder>() {
    private var items: List<BlockRule> = emptyList()

    class Holder(view: View) : RecyclerView.ViewHolder(view) {
        val pattern: TextView = view.findViewById(R.id.tvRulePattern)
        val note: TextView = view.findViewById(R.id.tvRuleNote)
        val enabled: Switch = view.findViewById(R.id.switchRule)
        val delete: Button = view.findViewById(R.id.btnDeleteRule)
    }

    fun submit(list: List<BlockRule>) {
        items = list
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): Holder =
        Holder(LayoutInflater.from(parent.context).inflate(R.layout.item_block_rule, parent, false))

    override fun onBindViewHolder(holder: Holder, position: Int) {
        val rule = items[position]
        val tag = holder.itemView.context.getString(if (rule.isDefault) R.string.block_default_tag else R.string.block_custom_tag)
        holder.pattern.text = PhoneNumber.displayPattern(rule.pattern)
        holder.note.text = if (rule.note.isBlank()) tag else tag + " - " + rule.note
        holder.enabled.setOnCheckedChangeListener(null)       // tránh gọi lại khi gán trạng thái
        holder.enabled.isChecked = rule.enabled
        holder.enabled.setOnCheckedChangeListener { _, checked -> onToggle(rule, checked) }
        holder.delete.setOnClickListener { onDelete(rule) }
    }

    override fun getItemCount(): Int = items.size
}
