import { DataTypes, Model, Optional } from 'sequelize';
import sequelize from '../config/database';

interface OrderItemAttributes {
  id: string;
  orderId: string;
  menuItemId: string;
  menuItemName: string;
  quantity: number;
  unitPrice: number;
  selectedOptions?: object;
  specialInstructions?: string;
  subtotal: number;
}

interface OrderItemCreationAttributes extends Optional<OrderItemAttributes, 'id' | 'selectedOptions' | 'specialInstructions'> {}

class OrderItem extends Model<OrderItemAttributes, OrderItemCreationAttributes> implements OrderItemAttributes {
  public id!: string;
  public orderId!: string;
  public menuItemId!: string;
  public menuItemName!: string;
  public quantity!: number;
  public unitPrice!: number;
  public selectedOptions?: object;
  public specialInstructions?: string;
  public subtotal!: number;
}

OrderItem.init(
  {
    id: {
      type: DataTypes.UUID,
      defaultValue: DataTypes.UUIDV4,
      primaryKey: true,
    },
    orderId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'order_id',
      references: {
        model: 'orders',
        key: 'id',
      },
    },
    menuItemId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'menu_item_id',
      references: {
        model: 'menu_items',
        key: 'id',
      },
    },
    menuItemName: {
      type: DataTypes.STRING(255),
      allowNull: false,
      field: 'menu_item_name',
    },
    quantity: {
      type: DataTypes.INTEGER,
      allowNull: false,
    },
    unitPrice: {
      type: DataTypes.DECIMAL(10, 2),
      allowNull: false,
      field: 'unit_price',
    },
    selectedOptions: {
      type: DataTypes.JSONB,
      allowNull: true,
      field: 'selected_options',
    },
    specialInstructions: {
      type: DataTypes.TEXT,
      allowNull: true,
      field: 'special_instructions',
    },
    subtotal: {
      type: DataTypes.DECIMAL(10, 2),
      allowNull: false,
    },
  },
  {
    sequelize,
    modelName: 'OrderItem',
    tableName: 'order_items',
    timestamps: true,
    underscored: true,
  }
);

export default OrderItem;
